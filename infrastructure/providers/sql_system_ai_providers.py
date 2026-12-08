"""SQLite adapter for System AI provider registry (#527 / #533)."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from pathlib import Path

from domain.providers.capabilities import capabilities_for, known_providers
from domain.providers.credentials import (
    CredentialStatus,
    key_hint_for_secret,
    new_credential_id,
)
from domain.providers.defaults_eligibility import is_eligible_for_default
from domain.providers.errors import (
    ProfileConflictError,
    ProfileCredentialError,
    ProfileValidationError,
)
from domain.providers.catalog_policy import CatalogReconcilePolicy
from domain.providers.model_capabilities import (
    CatalogRefreshHealth,
    ModelCapability,
    ProviderModelDescriptor,
)
from domain.providers.profiles import validate_base_url
from domain.providers.system_ai_providers import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_PROBE_TIMEOUT,
    DEFAULT_OPENROUTER_BASE_URL,
    SYSTEM_AI_V1_CONNECTABLE_PROVIDERS,
    ConnectionRefreshFingerprint,
    ProviderCardStatus,
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
    display_name_for,
    humanize_model_id,
    normalize_model_id,
    via_label_for,
)
from infrastructure.providers._vault import (
    CredentialVaultStoreError,
    deployment_metadata_from_row,
    encrypt_deployment_secret,
    ensure_migrations,
    now_iso,
    require_crypto,
)
from infrastructure.providers.secret_crypto import SecretCrypto

_CONNECTABLE = frozenset(SYSTEM_AI_V1_CONNECTABLE_PROVIDERS)
_REGISTERED = frozenset(known_providers())


class SystemAiProviderStoreError(RuntimeError):
    """SQLite access for System AI providers failed."""


class SqlSystemAiProvidersRepository:
    """Provider connections, models, and defaults with transactional writes."""

    def __init__(self, path: Path, *, crypto: SecretCrypto | None = None) -> None:
        self._path = path
        # Reads (defaults/cards/models) work without a vault key; writes that
        # encrypt secrets still call require_crypto(self._crypto).
        self._crypto = crypto
        ensure_migrations(path)

    # ---- reads ----

    def list_provider_cards(self) -> tuple[ProviderCardView, ...]:
        with self._connect(write=False) as connection:
            rows = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections "
                "ORDER BY provider"
            ).fetchall()
            return tuple(self._card_from_row(connection, row) for row in rows)

    def get_provider_card(self, provider: str) -> ProviderCardView | None:
        known = _require_provider_id(provider)
        with self._connect(write=False) as connection:
            row = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            if row is None:
                return None
            return self._card_from_row(connection, row)

    def list_models(self, provider: str) -> tuple[ProviderModelView, ...]:
        known = _require_provider_id(provider)
        with self._connect(write=False) as connection:
            rows = connection.execute(
                "SELECT * FROM deployment_ai_provider_models "
                "WHERE provider = ? ORDER BY model_id",
                (known,),
            ).fetchall()
            return tuple(_model_view_from_row(row) for row in rows)

    def list_eligible_default_models(
        self, provider_id: str, *, purpose: str
    ) -> tuple[ProviderModelView, ...]:
        known = _require_provider_id(provider_id)
        if purpose not in {"chat", "embedding", "judge"}:
            raise ProfileValidationError("purpose is invalid")
        with self._connect(write=False) as connection:
            connection_row = connection.execute(
                "SELECT status FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            if connection_row is None:
                return ()
            status = connection_row["status"]
            rows = connection.execute(
                "SELECT * FROM deployment_ai_provider_models "
                "WHERE provider = ? ORDER BY model_id",
                (known,),
            ).fetchall()
            eligible: list[ProviderModelView] = []
            for row in rows:
                view = _model_view_from_row(row)
                if is_eligible_for_default(
                    connection_status=status,
                    model_enabled=view.enabled,
                    model_availability=view.availability,
                    capability_status=view.capability_status,
                    supports_chat=view.supports_chat,
                    supports_embedding=view.supports_embedding,
                    purpose=purpose,  # type: ignore[arg-type]
                ):
                    eligible.append(view)
            return tuple(eligible)

    def get_defaults(self) -> SystemAiDefaults:
        with self._connect(write=False) as connection:
            row = connection.execute(
                "SELECT * FROM system_ai_defaults WHERE id = 1"
            ).fetchone()
            if row is None:
                return SystemAiDefaults(
                    chat_provider=None,
                    chat_model=None,
                    embedding_provider=None,
                    embedding_model=None,
                )
            attention = False
            try:
                attention = bool(int(row["configuration_requires_attention"]))
            except (KeyError, IndexError, TypeError, ValueError):
                attention = False
            return SystemAiDefaults(
                chat_provider=row["chat_provider"],
                chat_model=row["chat_model"],
                embedding_provider=row["embedding_provider"],
                embedding_model=row["embedding_model"],
                judge_provider=_row_optional_str(row, "judge_provider"),  # type: ignore[arg-type]
                judge_model=_row_optional_str(row, "judge_model"),
                configuration_requires_attention=attention,
            )

    def get_connection_fingerprint(
        self, provider_id: str
    ) -> ConnectionRefreshFingerprint | None:
        known = _require_provider_id(provider_id)
        with self._connect(write=False) as connection:
            row = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            if row is None:
                return None
            active = self._get_active_credential(connection, known)
            return ConnectionRefreshFingerprint(
                provider_id=known,
                status=row["status"],
                base_url=row["base_url"],
                active_credential_id=(
                    None if active is None else active.credential_id
                ),
                active_credential_key_hint=(
                    None if active is None else active.key_hint
                ),
                active_credential_updated_at=(
                    None if active is None else active.updated_at
                ),
            )

    # ---- writes ----

    def upsert_openrouter(
        self,
        *,
        base_url: str | None,
        request_timeout: float,
        api_key: str | None,
        actor_user_id: str,
        display_name: str | None = None,
    ) -> ProviderCardView:
        url = validate_base_url(
            "openrouter", (base_url or DEFAULT_OPENROUTER_BASE_URL).strip()
        )
        timeout = _require_timeout(request_timeout)
        actor = _require_actor(actor_user_id)
        name = (display_name or "").strip() or display_name_for("openrouter")
        with self._connect(write=True) as connection:
            now = now_iso()
            existing = connection.execute(
                "SELECT created_at FROM deployment_ai_provider_connections "
                "WHERE provider = ?",
                ("openrouter",),
            ).fetchone()
            created_at = existing["created_at"] if existing is not None else now
            connection.execute(
                "INSERT INTO deployment_ai_provider_connections ("
                "provider, display_name, base_url, request_timeout, probe_timeout, "
                "status, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, NULL, 'active', ?, ?) "
                "ON CONFLICT(provider) DO UPDATE SET "
                "display_name = excluded.display_name, "
                "base_url = excluded.base_url, "
                "request_timeout = excluded.request_timeout, "
                "probe_timeout = NULL, "
                "status = 'active', "
                "updated_at = excluded.updated_at",
                (
                    "openrouter",
                    name,
                    url,
                    timeout,
                    created_at,
                    now,
                ),
            )
            if api_key is not None and api_key.strip():
                self._create_or_rotate_credential(
                    connection,
                    provider="openrouter",
                    plaintext_secret=api_key.strip(),
                    actor_user_id=actor,
                )
            active = self._get_active_credential(connection, "openrouter")
            if active is None:
                raise ProfileCredentialError(
                    "openrouter_api_key is required to configure OpenRouter"
                )
            row = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                ("openrouter",),
            ).fetchone()
            assert row is not None
            return self._card_from_row(connection, row)

    def upsert_ollama(
        self,
        *,
        base_url: str | None,
        request_timeout: float,
        probe_timeout: float | None,
        display_name: str | None = None,
    ) -> ProviderCardView:
        url = validate_base_url(
            "ollama", (base_url or DEFAULT_OLLAMA_BASE_URL).strip()
        )
        timeout = _require_timeout(request_timeout)
        probe = (
            DEFAULT_OLLAMA_PROBE_TIMEOUT
            if probe_timeout is None
            else _require_timeout(probe_timeout)
        )
        name = (display_name or "").strip() or display_name_for("ollama")
        with self._connect(write=True) as connection:
            now = now_iso()
            existing = connection.execute(
                "SELECT created_at FROM deployment_ai_provider_connections "
                "WHERE provider = ?",
                ("ollama",),
            ).fetchone()
            created_at = existing["created_at"] if existing is not None else now
            connection.execute(
                "INSERT INTO deployment_ai_provider_connections ("
                "provider, display_name, base_url, request_timeout, probe_timeout, "
                "status, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, 'active', ?, ?) "
                "ON CONFLICT(provider) DO UPDATE SET "
                "display_name = excluded.display_name, "
                "base_url = excluded.base_url, "
                "request_timeout = excluded.request_timeout, "
                "probe_timeout = excluded.probe_timeout, "
                "status = 'active', "
                "updated_at = excluded.updated_at",
                (
                    "ollama",
                    name,
                    url,
                    timeout,
                    probe,
                    created_at,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                ("ollama",),
            ).fetchone()
            assert row is not None
            return self._card_from_row(connection, row)

    def rotate_provider_key(
        self, provider: str, *, api_key: str, actor_user_id: str
    ) -> ProviderCardView:
        known = _require_provider_id(provider)
        if known != "openrouter":
            raise ProfileValidationError(
                "API key rotation is only supported for OpenRouter"
            )
        secret = api_key.strip() if isinstance(api_key, str) else ""
        if not secret:
            raise ProfileValidationError("openrouter_api_key is required")
        actor = _require_actor(actor_user_id)
        with self._connect(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            if row is None:
                raise ProfileValidationError("provider is not configured")
            self._create_or_rotate_credential(
                connection,
                provider=known,
                plaintext_secret=secret,
                actor_user_id=actor,
            )
            connection.execute(
                "UPDATE deployment_ai_provider_connections SET status = 'active', "
                "updated_at = ? WHERE provider = ?",
                (now_iso(), known),
            )
            refreshed = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            assert refreshed is not None
            return self._card_from_row(connection, refreshed)

    def disable_provider(self, provider: str) -> ProviderCardView:
        return self._set_connection_status(provider, status="disabled")

    def revoke_provider(self, provider: str) -> ProviderCardView:
        return self._set_connection_status(provider, status="revoked")

    def enable_provider(self, provider: str) -> ProviderCardView:
        known = _require_provider_id(provider)
        with self._connect(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            if row is None:
                raise ProfileValidationError("provider is not configured")
            if row["status"] == "active":
                return self._card_from_row(connection, row)
            if row["status"] == "revoked":
                raise ProfileValidationError(
                    "revoked provider cannot be enabled; reconfigure the connection"
                )
            if known == "openrouter":
                disabled = connection.execute(
                    "SELECT id FROM deployment_ai_credentials "
                    "WHERE provider = ? AND status = ? "
                    "ORDER BY updated_at DESC, id DESC LIMIT 1",
                    (known, CredentialStatus.DISABLED.value),
                ).fetchone()
                if disabled is None:
                    raise ProfileCredentialError(
                        "openrouter_api_key is required to enable OpenRouter; "
                        "use Edit connection or Rotate key"
                    )
                connection.execute(
                    "UPDATE deployment_ai_credentials SET status = ?, updated_at = ? "
                    "WHERE id = ?",
                    (
                        CredentialStatus.ACTIVE.value,
                        now_iso(),
                        disabled["id"],
                    ),
                )
            connection.execute(
                "UPDATE deployment_ai_provider_connections SET status = 'active', "
                "updated_at = ? WHERE provider = ?",
                (now_iso(), known),
            )
            refreshed = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            assert refreshed is not None
            return self._card_from_row(connection, refreshed)


    def reveal_active_secret(self, provider: str) -> str | None:
        """Return the active plaintext secret for rediscovery probes, or None."""
        known = _require_provider_id(provider)
        if known != "openrouter":
            return None
        with self._connect(write=False) as connection:
            active = self._get_active_credential(connection, known)
            if active is None:
                return None
            from infrastructure.providers._vault import decrypt_deployment_secret

            row = connection.execute(
                "SELECT encrypted_secret, nonce, encryption_key_version, id, provider "
                "FROM deployment_ai_credentials WHERE id = ?",
                (active.credential_id,),
            ).fetchone()
            if row is None:
                return None
            return decrypt_deployment_secret(
                self._crypto,
                ciphertext=bytes(row["encrypted_secret"]),
                nonce=bytes(row["nonce"]),
                key_version=int(row["encryption_key_version"]),
                credential_id=row["id"],
                provider=row["provider"],
            )

    def ensure_model_row(
        self,
        provider: str,
        model_id: str,
        *,
        enabled: bool = True,
        supports_chat: bool = False,
        supports_embedding: bool = False,
        capability_status: str = "unverified",
        availability: str = "available",
        capability_source: str | None = None,
        verified_at: str | None = None,
    ) -> ProviderModelView:
        """Insert-if-missing model row; never overwrite existing evidence (#466)."""
        known = _require_provider_id(provider)
        mid = normalize_model_id(model_id)
        if capability_status not in {"verified", "unverified"}:
            raise ProfileValidationError("capability_status is invalid")
        if availability not in {"available", "unavailable"}:
            raise ProfileValidationError("availability is invalid")
        if capability_status == "unverified" and (supports_chat or supports_embedding):
            raise ProfileValidationError(
                "unverified models must not invent capabilities"
            )
        name = humanize_model_id(mid)
        with self._connect(write=True) as connection:
            existing = connection.execute(
                "SELECT * FROM deployment_ai_provider_models "
                "WHERE provider = ? AND model_id = ?",
                (known, mid),
            ).fetchone()
            if existing is not None:
                return _model_view_from_row(existing)
            now = now_iso()
            connection.execute(
                "INSERT INTO deployment_ai_provider_models ("
                "provider, model_id, display_name, supports_chat, "
                "supports_embedding, capability_status, capability_source, "
                "verified_at, availability, enabled, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    known,
                    mid,
                    name,
                    1 if supports_chat else 0,
                    1 if supports_embedding else 0,
                    capability_status,
                    capability_source,
                    verified_at,
                    availability,
                    1 if enabled else 0,
                    now,
                    now,
                ),
            )
            stored = connection.execute(
                "SELECT * FROM deployment_ai_provider_models "
                "WHERE provider = ? AND model_id = ?",
                (known, mid),
            ).fetchone()
            assert stored is not None
            return _model_view_from_row(stored)

    def set_model_enabled(
        self, provider: str, model_id: str, *, enabled: bool
    ) -> ProviderModelView:
        known = _require_provider_id(provider)
        mid = normalize_model_id(model_id)
        with self._connect(write=True) as connection:
            if not enabled:
                self._reject_if_model_used_by_defaults(
                    connection, known, mid, action="disabling"
                )
            cursor = connection.execute(
                "UPDATE deployment_ai_provider_models SET enabled = ?, updated_at = ? "
                "WHERE provider = ? AND model_id = ?",
                (1 if enabled else 0, now_iso(), known, mid),
            )
            if cursor.rowcount != 1:
                raise ProfileValidationError("model is not in the allowlist")
            stored = connection.execute(
                "SELECT * FROM deployment_ai_provider_models "
                "WHERE provider = ? AND model_id = ?",
                (known, mid),
            ).fetchone()
            assert stored is not None
            return _model_view_from_row(stored)

    def remove_model(self, provider: str, model_id: str) -> None:
        known = _require_provider_id(provider)
        mid = normalize_model_id(model_id)
        with self._connect(write=True) as connection:
            self._reject_if_model_used_by_defaults(
                connection, known, mid, action="removing"
            )
            cursor = connection.execute(
                "DELETE FROM deployment_ai_provider_models "
                "WHERE provider = ? AND model_id = ?",
                (known, mid),
            )
            if cursor.rowcount != 1:
                raise ProfileValidationError("model is not in the allowlist")

    def save_defaults(
        self,
        *,
        chat_provider: str | None,
        chat_model: str | None,
        embedding_provider: str | None,
        embedding_model: str | None,
        judge_update: tuple[str | None, str | None] | None = None,
    ) -> SystemAiDefaults:
        with self._connect(write=True) as connection:
            prior = connection.execute(
                "SELECT * FROM system_ai_defaults WHERE id = 1"
            ).fetchone()
            try:
                chat_p, chat_m = self._validate_default_pair(
                    connection,
                    provider=chat_provider,
                    model=chat_model,
                    purpose="chat",
                )
                emb_p, emb_m = self._validate_default_pair(
                    connection,
                    provider=embedding_provider,
                    model=embedding_model,
                    purpose="embedding",
                )
                if judge_update is None:
                    judge_p = (
                        _row_optional_str(prior, "judge_provider")
                        if prior is not None
                        else None
                    )
                    judge_m = (
                        _row_optional_str(prior, "judge_model")
                        if prior is not None
                        else None
                    )
                else:
                    judge_p, judge_m = self._validate_default_pair(
                        connection,
                        provider=judge_update[0],
                        model=judge_update[1],
                        purpose="judge",
                    )
            except ProfileValidationError:
                # Leave prior row unchanged (transaction rolls back on raise).
                raise
            now = now_iso()
            created_at = prior["created_at"] if prior is not None else now
            if judge_update is None:
                # Omit judge columns from UPDATE so concurrent Chat/Embedding
                # saves cannot overwrite a Judge update (#576).
                connection.execute(
                    "INSERT INTO system_ai_defaults ("
                    "id, chat_provider, chat_model, embedding_provider, embedding_model, "
                    "judge_provider, judge_model, created_at, updated_at, "
                    "configuration_requires_attention"
                    ") VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, 0) "
                    "ON CONFLICT(id) DO UPDATE SET "
                    "chat_provider = excluded.chat_provider, "
                    "chat_model = excluded.chat_model, "
                    "embedding_provider = excluded.embedding_provider, "
                    "embedding_model = excluded.embedding_model, "
                    "updated_at = excluded.updated_at, "
                    "configuration_requires_attention = 0",
                    (
                        chat_p,
                        chat_m,
                        emb_p,
                        emb_m,
                        judge_p,
                        judge_m,
                        created_at,
                        now,
                    ),
                )
            else:
                connection.execute(
                    "INSERT INTO system_ai_defaults ("
                    "id, chat_provider, chat_model, embedding_provider, embedding_model, "
                    "judge_provider, judge_model, created_at, updated_at, "
                    "configuration_requires_attention"
                    ") VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, 0) "
                    "ON CONFLICT(id) DO UPDATE SET "
                    "chat_provider = excluded.chat_provider, "
                    "chat_model = excluded.chat_model, "
                    "embedding_provider = excluded.embedding_provider, "
                    "embedding_model = excluded.embedding_model, "
                    "judge_provider = excluded.judge_provider, "
                    "judge_model = excluded.judge_model, "
                    "updated_at = excluded.updated_at, "
                    "configuration_requires_attention = 0",
                    (
                        chat_p,
                        chat_m,
                        emb_p,
                        emb_m,
                        judge_p,
                        judge_m,
                        created_at,
                        now,
                    ),
                )
            return SystemAiDefaults(
                chat_provider=chat_p,
                chat_model=chat_m,
                embedding_provider=emb_p,
                embedding_model=emb_m,
                judge_provider=judge_p,  # type: ignore[arg-type]
                judge_model=judge_m,
                configuration_requires_attention=False,
            )

    # ---- internals ----

    def _set_connection_status(
        self, provider: str, *, status: str
    ) -> ProviderCardView:
        known = _require_provider_id(provider)
        with self._connect(write=True) as connection:
            self._reject_if_provider_used_by_defaults(connection, known)
            row = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            if row is None:
                raise ProfileValidationError("provider is not configured")
            if row["status"] == "revoked" and status == "disabled":
                raise ProfileValidationError(
                    "revoked provider cannot be disabled; reconfigure the connection"
                )
            connection.execute(
                "UPDATE deployment_ai_provider_connections SET status = ?, "
                "updated_at = ? WHERE provider = ?",
                (status, now_iso(), known),
            )
            if known == "openrouter" and status in {"disabled", "revoked"}:
                if status == "revoked":
                    connection.execute(
                        "UPDATE deployment_ai_credentials SET status = ?, updated_at = ? "
                        "WHERE provider = ? AND status IN (?, ?)",
                        (
                            CredentialStatus.REVOKED.value,
                            now_iso(),
                            known,
                            CredentialStatus.ACTIVE.value,
                            CredentialStatus.DISABLED.value,
                        ),
                    )
                else:
                    connection.execute(
                        "UPDATE deployment_ai_credentials SET status = ?, updated_at = ? "
                        "WHERE provider = ? AND status = ?",
                        (
                            CredentialStatus.DISABLED.value,
                            now_iso(),
                            known,
                            CredentialStatus.ACTIVE.value,
                        ),
                    )
            refreshed = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            assert refreshed is not None
            return self._card_from_row(connection, refreshed)

    def _reject_if_provider_used_by_defaults(
        self, connection: sqlite3.Connection, provider: str
    ) -> None:
        defaults = connection.execute(
            "SELECT * FROM system_ai_defaults WHERE id = 1"
        ).fetchone()
        if defaults is not None and (
            defaults["chat_provider"] == provider
            or defaults["embedding_provider"] == provider
            or _row_optional_str(defaults, "judge_provider") == provider
        ):
            raise ProfileConflictError(
                "provider is used by AI defaults; change defaults before disabling"
            )

    def _model_used_by_defaults(
        self,
        connection: sqlite3.Connection,
        provider: str,
        model_id: str,
    ) -> bool:
        defaults = connection.execute(
            "SELECT * FROM system_ai_defaults WHERE id = 1"
        ).fetchone()
        return defaults is not None and (
            (
                defaults["chat_provider"] == provider
                and defaults["chat_model"] == model_id
            )
            or (
                defaults["embedding_provider"] == provider
                and defaults["embedding_model"] == model_id
            )
            or (
                _row_optional_str(defaults, "judge_provider") == provider
                and _row_optional_str(defaults, "judge_model") == model_id
            )
        )

    def _reject_if_model_used_by_defaults(
        self,
        connection: sqlite3.Connection,
        provider: str,
        model_id: str,
        *,
        action: str,
    ) -> None:
        if self._model_used_by_defaults(connection, provider, model_id):
            raise ProfileConflictError(
                f"model is used by AI defaults; change defaults before {action}"
            )

    def _validate_default_pair(
        self,
        connection: sqlite3.Connection,
        *,
        provider: str | None,
        model: str | None,
        purpose: str,
    ) -> tuple[str | None, str | None]:
        if provider is None and model is None:
            return None, None
        if provider is None or model is None:
            raise ProfileValidationError(
                f"{purpose} provider and model are required together"
            )
        known = _require_provider_id(provider)
        mid = normalize_model_id(model)
        row = connection.execute(
            "SELECT status FROM deployment_ai_provider_connections WHERE provider = ?",
            (known,),
        ).fetchone()
        if row is None:
            raise ProfileValidationError(f"{purpose} provider is not configured")
        if row["status"] == "disabled":
            raise ProfileValidationError(f"{purpose} provider is disabled")
        if row["status"] == "revoked":
            raise ProfileValidationError(f"{purpose} provider is revoked")
        if row["status"] != "active":
            raise ProfileValidationError(f"{purpose} provider is not active")
        model_row = connection.execute(
            "SELECT * FROM deployment_ai_provider_models "
            "WHERE provider = ? AND model_id = ?",
            (known, mid),
        ).fetchone()
        if model_row is None:
            raise ProfileValidationError(
                f"{purpose} model is not in the provider allowlist"
            )
        availability = _row_availability(model_row)
        if not is_eligible_for_default(
            connection_status=row["status"],
            model_enabled=bool(int(model_row["enabled"])),
            model_availability=availability,
            capability_status=model_row["capability_status"],
            supports_chat=bool(int(model_row["supports_chat"])),
            supports_embedding=bool(int(model_row["supports_embedding"])),
            purpose=purpose,  # type: ignore[arg-type]
        ):
            if not int(model_row["enabled"]):
                raise ProfileValidationError(f"{purpose} model is disabled")
            if availability != "available":
                raise ProfileValidationError(f"{purpose} model is unavailable")
            if model_row["capability_status"] != "verified":
                raise ProfileValidationError(
                    f"{purpose} model capability is unverified"
                )
            if purpose == "chat" and not int(model_row["supports_chat"]):
                raise ProfileValidationError("model does not support chat")
            if purpose == "embedding" and not int(model_row["supports_embedding"]):
                raise ProfileValidationError("model does not support embedding")
            raise ProfileValidationError(f"{purpose} model is not eligible")
        return known, mid

    def _create_or_rotate_credential(
        self,
        connection: sqlite3.Connection,
        *,
        provider: str,
        plaintext_secret: str,
        actor_user_id: str,
    ) -> None:
        crypto = require_crypto(self._crypto)
        active = self._get_active_credential(connection, provider)
        hint = key_hint_for_secret(plaintext_secret)
        now = now_iso()
        if active is None:
            credential_id = new_credential_id()
            envelope = encrypt_deployment_secret(
                crypto,
                plaintext_secret,
                credential_id=credential_id,
                provider=provider,
            )
            connection.execute(
                "INSERT INTO deployment_ai_credentials ("
                "id, provider, encrypted_secret, nonce, encryption_key_version, "
                "key_hint, status, created_by, created_at, updated_at, rotated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                (
                    credential_id,
                    provider,
                    envelope.ciphertext,
                    envelope.nonce,
                    envelope.key_version,
                    hint,
                    CredentialStatus.ACTIVE.value,
                    actor_user_id,
                    now,
                    now,
                ),
            )
            return
        envelope = encrypt_deployment_secret(
            crypto,
            plaintext_secret,
            credential_id=active.credential_id,
            provider=provider,
        )
        connection.execute(
            "UPDATE deployment_ai_credentials SET "
            "encrypted_secret = ?, nonce = ?, encryption_key_version = ?, "
            "key_hint = ?, updated_at = ?, rotated_at = ? "
            "WHERE id = ? AND status = ?",
            (
                envelope.ciphertext,
                envelope.nonce,
                envelope.key_version,
                hint,
                now,
                now,
                active.credential_id,
                CredentialStatus.ACTIVE.value,
            ),
        )

    def _get_active_credential(self, connection: sqlite3.Connection, provider: str):
        row = connection.execute(
            "SELECT * FROM deployment_ai_credentials "
            "WHERE provider = ? AND status = ?",
            (provider, CredentialStatus.ACTIVE.value),
        ).fetchone()
        return None if row is None else deployment_metadata_from_row(row)

    def apply_catalog_refresh(
        self,
        *,
        provider_id: str,
        snapshot: Sequence[ProviderModelDescriptor],
        verified_at: str,
        expected: ConnectionRefreshFingerprint,
        policy: CatalogReconcilePolicy,
    ) -> SystemAiDefaults:
        known = _require_provider_id(provider_id)
        with self._connect(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            if row is None:
                raise ProfileValidationError("provider is not configured")
            active = self._get_active_credential(connection, known)
            current = ConnectionRefreshFingerprint(
                provider_id=known,
                status=row["status"],
                base_url=row["base_url"],
                active_credential_id=(
                    None if active is None else active.credential_id
                ),
                active_credential_key_hint=(
                    None if active is None else active.key_hint
                ),
                active_credential_updated_at=(
                    None if active is None else active.updated_at
                ),
            )
            if current != expected or current.status != "active":
                raise ProfileConflictError(
                    "provider connection changed during catalog refresh"
                )
            now = now_iso()
            seen: set[str] = {
                normalize_model_id(descriptor.model_id) for descriptor in snapshot
            }
            existing_rows = connection.execute(
                "SELECT model_id FROM deployment_ai_provider_models WHERE provider = ?",
                (known,),
            ).fetchall()
            missing_ids = [
                existing_row["model_id"]
                for existing_row in existing_rows
                if existing_row["model_id"] not in seen
            ]
            protected_missing: list[str] = []
            deletable_missing: list[str] = []
            if policy.missing_models == "hard_delete":
                for mid in missing_ids:
                    if self._model_used_by_defaults(connection, known, mid):
                        protected_missing.append(mid)
                    else:
                        deletable_missing.append(mid)
            else:
                protected_missing = list(missing_ids)

            new_enabled = 1 if policy.new_models_enabled else 0
            for descriptor in snapshot:
                mid = normalize_model_id(descriptor.model_id)
                if descriptor.capability_status == "unverified":
                    # Inventory-only / unattested rows never stamp evidence (#551).
                    supports_chat = False
                    supports_embedding = False
                    row_verified_at: str | None = None
                else:
                    supports_chat = ModelCapability.CHAT in descriptor.capabilities
                    supports_embedding = (
                        ModelCapability.EMBEDDING in descriptor.capabilities
                    )
                    row_verified_at = verified_at
                name = descriptor.display_name.strip() or humanize_model_id(mid)
                existing = connection.execute(
                    "SELECT * FROM deployment_ai_provider_models "
                    "WHERE provider = ? AND model_id = ?",
                    (known, mid),
                ).fetchone()
                if existing is None:
                    connection.execute(
                        "INSERT INTO deployment_ai_provider_models ("
                        "provider, model_id, display_name, supports_chat, "
                        "supports_embedding, capability_status, capability_source, "
                        "verified_at, availability, enabled, created_at, updated_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'available', ?, ?, ?)",
                        (
                            known,
                            mid,
                            name,
                            1 if supports_chat else 0,
                            1 if supports_embedding else 0,
                            descriptor.capability_status,
                            descriptor.source,
                            row_verified_at,
                            new_enabled,
                            now,
                            now,
                        ),
                    )
                else:
                    connection.execute(
                        "UPDATE deployment_ai_provider_models SET "
                        "display_name = COALESCE(NULLIF(display_name, ''), ?), "
                        "supports_chat = ?, supports_embedding = ?, "
                        "capability_status = ?, capability_source = ?, "
                        "verified_at = ?, availability = 'available', "
                        "updated_at = ? "
                        "WHERE provider = ? AND model_id = ?",
                        (
                            name,
                            1 if supports_chat else 0,
                            1 if supports_embedding else 0,
                            descriptor.capability_status,
                            descriptor.source,
                            row_verified_at,
                            now,
                            known,
                            mid,
                        ),
                    )

            for mid in deletable_missing:
                connection.execute(
                    "DELETE FROM deployment_ai_provider_models "
                    "WHERE provider = ? AND model_id = ?",
                    (known, mid),
                )
            for mid in protected_missing:
                connection.execute(
                    "UPDATE deployment_ai_provider_models SET "
                    "availability = 'unavailable', updated_at = ? "
                    "WHERE provider = ? AND model_id = ?",
                    (now, known, mid),
                )
            connection.execute(
                "UPDATE deployment_ai_provider_connections SET "
                "catalog_refresh_health = 'ok', "
                "catalog_refresh_attempted_at = ?, "
                "catalog_refresh_succeeded_at = ?, "
                "updated_at = ? WHERE provider = ?",
                (verified_at, verified_at, now, known),
            )
            attention = _defaults_require_attention(connection)
            defaults_row = connection.execute(
                "SELECT * FROM system_ai_defaults WHERE id = 1"
            ).fetchone()
            if defaults_row is not None:
                connection.execute(
                    "UPDATE system_ai_defaults SET "
                    "configuration_requires_attention = ?, updated_at = ? "
                    "WHERE id = 1",
                    (1 if attention else 0, now),
                )
            return SystemAiDefaults(
                chat_provider=(
                    None if defaults_row is None else defaults_row["chat_provider"]
                ),
                chat_model=None if defaults_row is None else defaults_row["chat_model"],
                embedding_provider=(
                    None
                    if defaults_row is None
                    else defaults_row["embedding_provider"]
                ),
                embedding_model=(
                    None if defaults_row is None else defaults_row["embedding_model"]
                ),
                configuration_requires_attention=attention,
            )

    def mark_catalog_refresh_health(
        self,
        provider_id: str,
        *,
        health: CatalogRefreshHealth,
        attempted_at: str,
    ) -> ProviderCardView:
        known = _require_provider_id(provider_id)
        if health not in {"ok", "stale", "unavailable"}:
            raise ProfileValidationError("catalog refresh health is invalid")
        with self._connect(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            if row is None:
                raise ProfileValidationError("provider is not configured")
            connection.execute(
                "UPDATE deployment_ai_provider_connections SET "
                "catalog_refresh_health = ?, catalog_refresh_attempted_at = ?, "
                "updated_at = ? WHERE provider = ?",
                (health, attempted_at, now_iso(), known),
            )
            refreshed = connection.execute(
                "SELECT * FROM deployment_ai_provider_connections WHERE provider = ?",
                (known,),
            ).fetchone()
            assert refreshed is not None
            return self._card_from_row(connection, refreshed)

    def _card_from_row(
        self, connection: sqlite3.Connection, row: sqlite3.Row
    ) -> ProviderCardView:
        provider = row["provider"]
        available_count = connection.execute(
            "SELECT COUNT(*) AS n FROM deployment_ai_provider_models "
            "WHERE provider = ?",
            (provider,),
        ).fetchone()["n"]
        count = connection.execute(
            "SELECT COUNT(*) AS n FROM deployment_ai_provider_models "
            "WHERE provider = ? AND enabled = 1",
            (provider,),
        ).fetchone()["n"]
        hint: str | None = None
        credential_status = None
        active_credential_id: str | None = None
        connection_status = row["status"]
        card_status: ProviderCardStatus
        if connection_status == "disabled":
            card_status = "disabled"
        elif connection_status == "revoked":
            card_status = "revoked"
        elif provider == "ollama":
            card_status = "active"
        else:
            active = self._get_active_credential(connection, provider)
            if active is not None:
                card_status = "active"
                hint = active.key_hint
                credential_status = "active"
                active_credential_id = active.credential_id
            else:
                terminal = connection.execute(
                    "SELECT * FROM deployment_ai_credentials "
                    "WHERE provider = ? AND status IN (?, ?) "
                    "ORDER BY updated_at DESC, id DESC LIMIT 1",
                    (
                        provider,
                        CredentialStatus.DISABLED.value,
                        CredentialStatus.REVOKED.value,
                    ),
                ).fetchone()
                if terminal is None:
                    card_status = "active"
                    credential_status = "missing"
                else:
                    cred = deployment_metadata_from_row(terminal)
                    hint = cred.key_hint
                    if cred.status == CredentialStatus.REVOKED:
                        card_status = "revoked"
                        credential_status = "revoked"
                    else:
                        card_status = "disabled"
                        credential_status = "disabled"
        return ProviderCardView(
            provider=provider,
            display_name=row["display_name"],
            status=card_status,
            base_url=row["base_url"],
            request_timeout=float(row["request_timeout"]),
            probe_timeout=(
                None if row["probe_timeout"] is None else float(row["probe_timeout"])
            ),
            credential_key_hint=hint,
            credential_status=credential_status,
            available_model_count=int(available_count),
            allowed_model_count=int(count),
            supports_embeddings=capabilities_for(provider).embeddings,
            catalog_refresh_health=_row_optional_str(row, "catalog_refresh_health"),  # type: ignore[arg-type]
            catalog_refresh_attempted_at=_row_optional_str(
                row, "catalog_refresh_attempted_at"
            ),
            catalog_refresh_succeeded_at=_row_optional_str(
                row, "catalog_refresh_succeeded_at"
            ),
            active_credential_id=active_credential_id,
        )

    def _connect(self, *, write: bool):
        try:
            connection = sqlite3.connect(self._path)
        except sqlite3.Error as error:
            raise CredentialVaultStoreError(
                "could not open catalog for system AI providers"
            ) from error
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        begin = "BEGIN IMMEDIATE" if write else "BEGIN"

        class _Ctx:
            def __enter__(self_inner):
                try:
                    connection.execute(begin)
                except sqlite3.Error as error:
                    connection.close()
                    raise CredentialVaultStoreError(
                        "could not begin system AI providers transaction"
                    ) from error
                return connection

            def __exit__(self_inner, exc_type, exc, tb):
                try:
                    if exc_type is not None:
                        if connection.in_transaction:
                            connection.execute("ROLLBACK")
                    else:
                        connection.execute("COMMIT")
                finally:
                    connection.close()
                return False

        return _Ctx()


def _model_view_from_row(row: sqlite3.Row) -> ProviderModelView:
    provider = row["provider"]
    model_id = row["model_id"]
    return ProviderModelView(
        provider=provider,
        model_id=model_id,
        display_name=row["display_name"] or humanize_model_id(model_id),
        via_label=via_label_for(provider),
        supports_chat=bool(int(row["supports_chat"])),
        supports_embedding=bool(int(row["supports_embedding"])),
        capability_status=row["capability_status"],
        enabled=bool(int(row["enabled"])),
        updated_at=row["updated_at"],
        availability=_row_availability(row),
        capability_source=_row_optional_str(row, "capability_source"),
        verified_at=_row_optional_str(row, "verified_at"),
    )


def _row_availability(row: sqlite3.Row) -> str:
    try:
        value = row["availability"]
    except (KeyError, IndexError):
        return "available"
    if value in {"available", "unavailable"}:
        return value
    return "available"


def _row_optional_str(row: sqlite3.Row, column: str) -> str | None:
    try:
        value = row[column]
    except (KeyError, IndexError):
        return None
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _defaults_require_attention(connection: sqlite3.Connection) -> bool:
    defaults = connection.execute(
        "SELECT * FROM system_ai_defaults WHERE id = 1"
    ).fetchone()
    if defaults is None:
        return False
    for purpose, provider_col, model_col in (
        ("chat", "chat_provider", "chat_model"),
        ("embedding", "embedding_provider", "embedding_model"),
    ):
        provider = defaults[provider_col]
        model_id = defaults[model_col]
        if provider is None and model_id is None:
            continue
        if provider is None or model_id is None:
            return True
        connection_row = connection.execute(
            "SELECT status FROM deployment_ai_provider_connections WHERE provider = ?",
            (provider,),
        ).fetchone()
        if connection_row is None:
            return True
        model_row = connection.execute(
            "SELECT * FROM deployment_ai_provider_models "
            "WHERE provider = ? AND model_id = ?",
            (provider, model_id),
        ).fetchone()
        if model_row is None:
            return True
        if not is_eligible_for_default(
            connection_status=connection_row["status"],
            model_enabled=bool(int(model_row["enabled"])),
            model_availability=_row_availability(model_row),  # type: ignore[arg-type]
            capability_status=model_row["capability_status"],
            supports_chat=bool(int(model_row["supports_chat"])),
            supports_embedding=bool(int(model_row["supports_embedding"])),
            purpose=purpose,  # type: ignore[arg-type]
        ):
            return True
    return False


def _require_provider_id(provider: str) -> str:
    raw = provider.strip().lower() if isinstance(provider, str) else ""
    if not raw or raw not in _REGISTERED:
        raise ProfileValidationError("provider is not supported")
    return raw


def _require_timeout(value: float) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ProfileValidationError("request_timeout is invalid")
    number = float(value)
    if number <= 0:
        raise ProfileValidationError("request_timeout is invalid")
    return number


def _require_actor(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ProfileValidationError("actor_user_id is required")
    return raw.strip()
