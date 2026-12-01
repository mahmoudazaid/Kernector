"""Atomic System AI Settings repository under one BEGIN IMMEDIATE (#465)."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from pathlib import Path

from domain.providers.credentials import (
    CredentialStatus,
    key_hint_for_secret,
    new_credential_id,
)
from domain.providers.errors import ProfileCredentialError
from domain.providers.system_ai import (
    OpenRouterCredentialStatus,
    SYSTEM_AI_PURPOSE_NOTES,
    SystemAiSettingsView,
    canonical_allowed_chat_models_json,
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
from infrastructure.providers.sql_system_ai import (
    SystemAiConfigurationStoreError,
    _from_row,
)


class SqlSystemAiSettingsRepository:
    """Read/write System AI Settings with credential+config atomicity."""

    def __init__(self, path: Path, *, crypto: SecretCrypto | None = None) -> None:
        self._path = path
        self._crypto = require_crypto(crypto)
        ensure_migrations(path)

    def get_view(self) -> SystemAiSettingsView:
        try:
            connection = sqlite3.connect(self._path)
        except sqlite3.Error as error:
            raise CredentialVaultStoreError(
                "could not open catalog for system AI settings"
            ) from error
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("BEGIN")
            view = self._build_view(connection)
            connection.execute("COMMIT")
            return view
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def save(
        self,
        *,
        primary_provider: str,
        provider_base_url: str | None,
        default_chat_model: str,
        allowed_chat_models: Sequence[str],
        embedding_model: str,
        provider_timeout: float,
        ollama_base_url: str | None,
        ollama_default_model: str | None,
        ollama_timeout: float | None,
        ollama_probe_timeout: float | None,
        openrouter_api_key: str | None,
        actor_user_id: str,
    ) -> SystemAiSettingsView:
        try:
            connection = sqlite3.connect(self._path)
        except sqlite3.Error as error:
            raise CredentialVaultStoreError(
                "could not open catalog for system AI settings"
            ) from error
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as error:
            connection.close()
            raise CredentialVaultStoreError(
                "could not begin system AI settings transaction"
            ) from error
        try:
            if openrouter_api_key is not None:
                self._create_or_rotate_openrouter(
                    connection,
                    plaintext_secret=openrouter_api_key,
                    actor_user_id=actor_user_id,
                )
            openrouter = self._get_active_openrouter(connection)
            if openrouter is None:
                raise ProfileCredentialError(
                    "active openrouter credential is required for embedding"
                )
            credential_id = (
                openrouter.credential_id if primary_provider == "openrouter" else None
            )
            self._upsert_configuration(
                connection,
                primary_provider=primary_provider,
                provider_base_url=provider_base_url,
                credential_id=credential_id,
                default_chat_model=default_chat_model,
                allowed_chat_models=allowed_chat_models,
                embedding_model=embedding_model,
                provider_timeout=provider_timeout,
                ollama_base_url=ollama_base_url,
                ollama_default_model=ollama_default_model,
                ollama_timeout=ollama_timeout,
                ollama_probe_timeout=ollama_probe_timeout,
            )
            view = self._build_view(connection)
            connection.execute("COMMIT")
            return view
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def _create_or_rotate_openrouter(
        self,
        connection: sqlite3.Connection,
        *,
        plaintext_secret: str,
        actor_user_id: str,
    ) -> None:
        active = self._get_active_openrouter(connection)
        hint = key_hint_for_secret(plaintext_secret)
        now = now_iso()
        if active is None:
            credential_id = new_credential_id()
            envelope = encrypt_deployment_secret(
                self._crypto,
                plaintext_secret,
                credential_id=credential_id,
                provider="openrouter",
            )
            try:
                connection.execute(
                    "INSERT INTO deployment_ai_credentials ("
                    "id, provider, encrypted_secret, nonce, "
                    "encryption_key_version, key_hint, status, created_by, "
                    "created_at, updated_at, rotated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                    (
                        credential_id,
                        "openrouter",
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
            except sqlite3.IntegrityError as error:
                raise ProfileCredentialError(
                    "active openrouter credential already exists"
                ) from error
            except sqlite3.Error as error:
                raise CredentialVaultStoreError(
                    "could not insert openrouter credential"
                ) from error
            return

        envelope = encrypt_deployment_secret(
            self._crypto,
            plaintext_secret,
            credential_id=active.credential_id,
            provider="openrouter",
        )
        try:
            cursor = connection.execute(
                "UPDATE deployment_ai_credentials SET "
                "encrypted_secret = ?, nonce = ?, encryption_key_version = ?, "
                "key_hint = ?, updated_at = ?, rotated_at = ? "
                "WHERE provider = ? AND status = ? AND id = ?",
                (
                    envelope.ciphertext,
                    envelope.nonce,
                    envelope.key_version,
                    hint,
                    now,
                    now,
                    "openrouter",
                    CredentialStatus.ACTIVE.value,
                    active.credential_id,
                ),
            )
        except sqlite3.Error as error:
            raise CredentialVaultStoreError(
                "could not rotate openrouter credential"
            ) from error
        if cursor.rowcount != 1:
            raise ProfileCredentialError("active openrouter credential not found")

    def _upsert_configuration(
        self,
        connection: sqlite3.Connection,
        *,
        primary_provider: str,
        provider_base_url: str | None,
        credential_id: str | None,
        default_chat_model: str,
        allowed_chat_models: Sequence[str],
        embedding_model: str,
        provider_timeout: float,
        ollama_base_url: str | None,
        ollama_default_model: str | None,
        ollama_timeout: float | None,
        ollama_probe_timeout: float | None,
    ) -> None:
        now = now_iso()
        allowed_json = canonical_allowed_chat_models_json(tuple(allowed_chat_models))
        try:
            existing = connection.execute(
                "SELECT created_at FROM system_ai_configuration WHERE id = 1"
            ).fetchone()
            created_at = existing["created_at"] if existing is not None else now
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
                    primary_provider,
                    provider_base_url,
                    credential_id,
                    default_chat_model,
                    allowed_json,
                    embedding_model,
                    provider_timeout,
                    ollama_base_url,
                    ollama_default_model,
                    ollama_timeout,
                    ollama_probe_timeout,
                    created_at,
                    now,
                ),
            )
        except sqlite3.Error as error:
            raise SystemAiConfigurationStoreError(
                "could not upsert system AI configuration"
            ) from error

    def _get_active_openrouter(self, connection: sqlite3.Connection):
        row = connection.execute(
            "SELECT * FROM deployment_ai_credentials "
            "WHERE provider = ? AND status = ?",
            ("openrouter", CredentialStatus.ACTIVE.value),
        ).fetchone()
        return None if row is None else deployment_metadata_from_row(row)

    def _openrouter_credential_meta(
        self, connection: sqlite3.Connection
    ) -> tuple[OpenRouterCredentialStatus, str | None]:
        active = self._get_active_openrouter(connection)
        if active is not None:
            return "active", active.key_hint
        row = connection.execute(
            "SELECT * FROM deployment_ai_credentials "
            "WHERE provider = ? AND status IN (?, ?) "
            "ORDER BY updated_at DESC, id DESC LIMIT 1",
            (
                "openrouter",
                CredentialStatus.DISABLED.value,
                CredentialStatus.REVOKED.value,
            ),
        ).fetchone()
        if row is None:
            return "missing", None
        credential = deployment_metadata_from_row(row)
        status: OpenRouterCredentialStatus
        if credential.status == CredentialStatus.DISABLED:
            status = "disabled"
        else:
            status = "revoked"
        return status, credential.key_hint

    def _build_view(self, connection: sqlite3.Connection) -> SystemAiSettingsView:
        status, hint = self._openrouter_credential_meta(connection)
        try:
            row = connection.execute(
                "SELECT * FROM system_ai_configuration WHERE id = 1"
            ).fetchone()
        except sqlite3.Error as error:
            raise SystemAiConfigurationStoreError(
                "could not read system AI configuration"
            ) from error
        if row is None:
            return SystemAiSettingsView(
                configured=False,
                primary_provider=None,
                provider_base_url=None,
                default_chat_model=None,
                allowed_chat_models=(),
                embedding_model=None,
                provider_timeout=None,
                ollama_base_url=None,
                ollama_default_model=None,
                ollama_timeout=None,
                ollama_probe_timeout=None,
                openrouter_credential_status=status,
                openrouter_credential_key_hint=hint,
                purpose_notes=SYSTEM_AI_PURPOSE_NOTES,
            )
        configuration = _from_row(row)
        return SystemAiSettingsView(
            configured=True,
            primary_provider=configuration.primary_provider,
            provider_base_url=configuration.provider_base_url,
            default_chat_model=configuration.default_chat_model,
            allowed_chat_models=configuration.allowed_chat_models,
            embedding_model=configuration.embedding_model,
            provider_timeout=configuration.provider_timeout,
            ollama_base_url=configuration.ollama_base_url,
            ollama_default_model=configuration.ollama_default_model,
            ollama_timeout=configuration.ollama_timeout,
            ollama_probe_timeout=configuration.ollama_probe_timeout,
            openrouter_credential_status=status,
            openrouter_credential_key_hint=hint,
            purpose_notes=SYSTEM_AI_PURPOSE_NOTES,
        )
