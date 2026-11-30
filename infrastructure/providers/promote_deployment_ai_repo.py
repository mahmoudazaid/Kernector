"""Private single-connection repository for deployment AI promotion (#520)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from domain.providers.credentials import CredentialStatus
from domain.providers.errors import PromoteDeploymentAiError
from domain.providers.profiles import is_credentialless_provider
from domain.providers.promotion import (
    PromoteDeploymentAiResult,
    PromotionSettingsDefaults,
)
from domain.providers.system_ai import canonical_allowed_chat_models_json
from infrastructure.catalog.workspace import require_workspace_id
from infrastructure.providers._vault import (
    CredentialVaultStoreError,
    decrypt_secret,
    encrypt_deployment_secret,
    ensure_migrations,
    now_iso,
)
from infrastructure.providers.secret_crypto import SecretCrypto, SecretCryptoError

_AMBIGUOUS_HINT = (
    "multiple workspace AI configurations found; rerun with "
    "--from-workspace <workspace_id> "
    "(python -m presentation.cli.migrate_deployment_ai --from-workspace <id>)"
)


class SqlDeploymentAiPromotionRepository:
    """Atomic promotion under one BEGIN IMMEDIATE connection."""

    def __init__(self, path: Path, *, crypto: SecretCrypto | None = None) -> None:
        self._path = path
        # Only needed to decrypt legacy rows; absent keys fail at that point.
        self._crypto = crypto
        ensure_migrations(path)

    def promote(
        self,
        *,
        from_workspace: str | None,
        defaults: PromotionSettingsDefaults,
    ) -> PromoteDeploymentAiResult:
        try:
            connection = sqlite3.connect(self._path)
        except sqlite3.Error as error:
            raise PromoteDeploymentAiError(
                "could not open catalog for deployment AI promotion"
            ) from error
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as error:
            connection.close()
            raise PromoteDeploymentAiError(
                "could not begin deployment AI promotion transaction"
            ) from error
        try:
            result = self._promote_in_transaction(
                connection,
                from_workspace=from_workspace,
                defaults=defaults,
            )
            connection.execute("COMMIT")
            return result
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def _promote_in_transaction(
        self,
        connection: sqlite3.Connection,
        *,
        from_workspace: str | None,
        defaults: PromotionSettingsDefaults,
    ) -> PromoteDeploymentAiResult:
        state = connection.execute(
            "SELECT completed, source_workspace_id FROM deployment_ai_promotion_state "
            "WHERE id = 1"
        ).fetchone()
        if state is not None and int(state["completed"]) == 1:
            recorded = state["source_workspace_id"]
            if from_workspace is not None and recorded is not None and from_workspace != recorded:
                raise PromoteDeploymentAiError(
                    "deployment AI promotion already completed from a different "
                    f"workspace ({recorded}); refusing --from-workspace {from_workspace}"
                )
            if from_workspace is not None and recorded is None:
                raise PromoteDeploymentAiError(
                    "deployment AI promotion already completed with no source workspace; "
                    f"refusing --from-workspace {from_workspace}"
                )
            return PromoteDeploymentAiResult(
                completed=True,
                source_workspace_id=recorded,
                already_completed=True,
            )

        workspace_ids = _discover_legacy_workspaces(connection)
        source: str | None
        if not workspace_ids:
            if from_workspace is not None:
                raise PromoteDeploymentAiError(
                    "no legacy workspace AI configuration found for "
                    f"--from-workspace {from_workspace}"
                )
            source = None
            self._mark_completed(connection, source_workspace_id=None)
            return PromoteDeploymentAiResult(
                completed=True,
                source_workspace_id=None,
                already_completed=False,
                credentials_promoted=0,
                configuration_written=False,
            )

        if len(workspace_ids) > 1 and from_workspace is None:
            listed = ", ".join(sorted(workspace_ids))
            raise PromoteDeploymentAiError(f"{_AMBIGUOUS_HINT}; workspaces: {listed}")

        if from_workspace is not None:
            try:
                claimed = require_workspace_id(from_workspace)
            except ValueError as error:
                raise PromoteDeploymentAiError("invalid --from-workspace") from error
            if claimed not in workspace_ids:
                raise PromoteDeploymentAiError(
                    f"workspace {claimed!r} has no legacy AI configuration"
                )
            source = claimed
        else:
            source = next(iter(workspace_ids))

        chat = _load_active_profile(connection, source, "chat")
        embedding = _load_active_profile(connection, source, "embedding")
        if chat is None:
            raise PromoteDeploymentAiError(
                f"active chat profile missing for workspace {source}"
            )
        if embedding is None:
            raise PromoteDeploymentAiError(
                f"active embedding profile missing for workspace {source}"
            )
        if embedding["provider"] != "openrouter":
            raise PromoteDeploymentAiError(
                "legacy embedding provider is not supported for v1 "
                f"(got {embedding['provider']!r}; require openrouter)"
            )

        required_credential_ids: list[str] = []
        chat_provider = chat["provider"]
        chat_credential_id = chat["credential_id"]
        if is_credentialless_provider(chat_provider):
            if chat_credential_id is not None:
                raise PromoteDeploymentAiError(
                    "chat profile credential must be omitted for credentialless provider"
                )
        else:
            if not chat_credential_id:
                raise PromoteDeploymentAiError(
                    "active chat profile is missing credential_id"
                )
            required_credential_ids.append(str(chat_credential_id))

        embedding_credential_id = embedding["credential_id"]
        if not embedding_credential_id:
            raise PromoteDeploymentAiError(
                "active embedding profile is missing credential_id"
            )
        required_credential_ids.append(str(embedding_credential_id))

        # Deduplicate while preserving order.
        seen: set[str] = set()
        unique_ids: list[str] = []
        for credential_id in required_credential_ids:
            if credential_id not in seen:
                seen.add(credential_id)
                unique_ids.append(credential_id)

        id_map: dict[str, str] = {}
        for legacy_id in unique_ids:
            new_id = self._promote_credential(
                connection, workspace_id=source, legacy_credential_id=legacy_id
            )
            id_map[legacy_id] = new_id

        primary_chat_credential_id = (
            None
            if is_credentialless_provider(chat_provider)
            else id_map[str(chat_credential_id)]
        )
        # Ensure OpenRouter embedding credential was promoted (may equal chat).
        if str(embedding_credential_id) not in id_map:
            raise PromoteDeploymentAiError("embedding credential was not promoted")

        provider_timeout = defaults.provider_timeout_by_provider.get(
            chat_provider, defaults.ollama_timeout
        )
        now = now_iso()
        allowed_json = canonical_allowed_chat_models_json((chat["model_id"],))
        try:
            connection.execute(
                "INSERT INTO system_ai_configuration ("
                "id, primary_provider, provider_base_url, credential_id, "
                "default_chat_model, allowed_chat_models_json, embedding_model, "
                "provider_timeout, ollama_base_url, ollama_default_model, "
                "ollama_timeout, ollama_probe_timeout, created_at, updated_at"
                ") VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "primary_provider = excluded.primary_provider, "
                "provider_base_url = excluded.provider_base_url, "
                "credential_id = excluded.credential_id, "
                "default_chat_model = excluded.default_chat_model, "
                "allowed_chat_models_json = excluded.allowed_chat_models_json, "
                "embedding_model = excluded.embedding_model, "
                "provider_timeout = excluded.provider_timeout, "
                "ollama_base_url = excluded.ollama_base_url, "
                "ollama_default_model = excluded.ollama_default_model, "
                "ollama_timeout = excluded.ollama_timeout, "
                "ollama_probe_timeout = excluded.ollama_probe_timeout, "
                "updated_at = excluded.updated_at",
                (
                    chat_provider,
                    chat["base_url"],
                    primary_chat_credential_id,
                    chat["model_id"],
                    allowed_json,
                    embedding["model_id"],
                    provider_timeout,
                    defaults.ollama_base_url,
                    defaults.ollama_default_model,
                    defaults.ollama_timeout,
                    defaults.ollama_probe_timeout,
                    now,
                    now,
                ),
            )
        except sqlite3.Error as error:
            raise PromoteDeploymentAiError(
                "could not write system AI configuration"
            ) from error

        self._mark_completed(connection, source_workspace_id=source)
        return PromoteDeploymentAiResult(
            completed=True,
            source_workspace_id=source,
            already_completed=False,
            credentials_promoted=len(unique_ids),
            configuration_written=True,
        )

    def _promote_credential(
        self,
        connection: sqlite3.Connection,
        *,
        workspace_id: str,
        legacy_credential_id: str,
    ) -> str:
        row = connection.execute(
            "SELECT * FROM workspace_ai_credentials "
            "WHERE workspace_id = ? AND id = ?",
            (workspace_id, legacy_credential_id),
        ).fetchone()
        if row is None:
            raise PromoteDeploymentAiError(
                "referenced legacy credential is missing"
            )
        if row["status"] != CredentialStatus.ACTIVE.value:
            raise PromoteDeploymentAiError(
                "referenced legacy credential is not active"
            )
        provider = row["provider"]
        crypto = self._crypto
        if crypto is None:
            raise PromoteDeploymentAiError("credential vault master key is required")
        try:
            plaintext = decrypt_secret(
                crypto,
                ciphertext=bytes(row["encrypted_secret"]),
                nonce=bytes(row["nonce"]),
                key_version=int(row["encryption_key_version"]),
                credential_id=row["id"],
                workspace_id=workspace_id,
                provider=provider,
            )
        except (SecretCryptoError, CredentialVaultStoreError, UnicodeDecodeError) as error:
            raise PromoteDeploymentAiError(
                "referenced legacy credential could not be decrypted"
            ) from error

        # Keep the same credential id when possible so FK-style references stay simple.
        new_id = row["id"]
        existing = connection.execute(
            "SELECT id, provider, status FROM deployment_ai_credentials WHERE id = ?",
            (new_id,),
        ).fetchone()
        if existing is not None:
            if existing["provider"] != provider:
                raise PromoteDeploymentAiError(
                    "deployment credential id conflict for provider"
                )
            return new_id

        active_same_provider = connection.execute(
            "SELECT id FROM deployment_ai_credentials "
            "WHERE provider = ? AND status = ?",
            (provider, CredentialStatus.ACTIVE.value),
        ).fetchone()
        if active_same_provider is not None:
            # Dedup path: another promoted credential already covers this provider.
            return str(active_same_provider["id"])

        envelope = encrypt_deployment_secret(
            crypto,
            plaintext,
            credential_id=new_id,
            provider=provider,
        )
        now = now_iso()
        try:
            connection.execute(
                "INSERT INTO deployment_ai_credentials ("
                "id, provider, encrypted_secret, nonce, encryption_key_version, "
                "key_hint, status, created_by, created_at, updated_at, rotated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_id,
                    provider,
                    envelope.ciphertext,
                    envelope.nonce,
                    envelope.key_version,
                    row["key_hint"],
                    CredentialStatus.ACTIVE.value,
                    row["created_by"],
                    now,
                    now,
                    row["rotated_at"],
                ),
            )
        except sqlite3.Error as error:
            raise PromoteDeploymentAiError(
                "could not write deployment credential"
            ) from error
        return new_id

    def _mark_completed(
        self, connection: sqlite3.Connection, *, source_workspace_id: str | None
    ) -> None:
        now = now_iso()
        connection.execute(
            "INSERT INTO deployment_ai_promotion_state ("
            "id, completed, source_workspace_id, completed_at, updated_at"
            ") VALUES (1, 1, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "completed = 1, "
            "source_workspace_id = excluded.source_workspace_id, "
            "completed_at = excluded.completed_at, "
            "updated_at = excluded.updated_at",
            (source_workspace_id, now, now),
        )


def _discover_legacy_workspaces(connection: sqlite3.Connection) -> set[str]:
    workspaces: set[str] = set()
    for table in ("workspace_ai_credentials", "workspace_ai_profiles"):
        try:
            rows = connection.execute(
                f"SELECT DISTINCT workspace_id FROM {table}"
            ).fetchall()
        except sqlite3.Error:
            continue
        for row in rows:
            workspaces.add(str(row["workspace_id"]))
    return workspaces


def _load_active_profile(
    connection: sqlite3.Connection, workspace_id: str, purpose: str
) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM workspace_ai_profiles "
        "WHERE workspace_id = ? AND purpose = ? AND status = ?",
        (workspace_id, purpose, "active"),
    ).fetchone()
