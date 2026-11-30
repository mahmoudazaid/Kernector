"""SQLite DeploymentCredentialStore adapter (#520)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from domain.providers.credentials import CredentialStatus, DeploymentCredential
from domain.providers.errors import CredentialConflictError, CredentialNotFoundError
from infrastructure.providers._vault import (
    CredentialVaultStoreError,
    deployment_metadata_from_row,
    encrypt_deployment_secret,
    ensure_migrations,
    now_iso,
    require_crypto,
    vault_connection,
)
from infrastructure.providers.secret_crypto import SecretCrypto


class SqlDeploymentCredentialStore:
    """Deployment-bound credential persistence (metadata + encrypted writes)."""

    def __init__(self, path: Path, *, crypto: SecretCrypto | None = None) -> None:
        self._path = path
        self._crypto = require_crypto(crypto)
        ensure_migrations(path)

    def insert_active(
        self,
        *,
        credential_id: str,
        provider: str,
        plaintext_secret: str,
        key_hint: str,
        created_by: str,
    ) -> DeploymentCredential:
        envelope = encrypt_deployment_secret(
            self._crypto,
            plaintext_secret,
            credential_id=credential_id,
            provider=provider,
        )
        now = now_iso()
        with vault_connection(self._path, write=True) as connection:
            try:
                connection.execute(
                    "INSERT INTO deployment_ai_credentials ("
                    "id, provider, encrypted_secret, nonce, "
                    "encryption_key_version, key_hint, status, created_by, "
                    "created_at, updated_at, rotated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                    (
                        credential_id,
                        provider,
                        envelope.ciphertext,
                        envelope.nonce,
                        envelope.key_version,
                        key_hint,
                        CredentialStatus.ACTIVE.value,
                        created_by,
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise CredentialConflictError(
                    "active credential already exists for provider"
                ) from error
            except sqlite3.Error as error:
                raise CredentialVaultStoreError(
                    "could not insert deployment credential"
                ) from error
        metadata = self.get(credential_id)
        if metadata is None:
            raise CredentialVaultStoreError("deployment credential insert did not persist")
        return metadata

    def replace_active_secret(
        self, provider: str, plaintext_secret: str, *, key_hint: str
    ) -> DeploymentCredential:
        return self._rewrite_active_secret(
            provider, plaintext_secret, key_hint=key_hint, mark_rotated=False
        )

    def rotate_active_secret(
        self, provider: str, plaintext_secret: str, *, key_hint: str
    ) -> DeploymentCredential:
        return self._rewrite_active_secret(
            provider, plaintext_secret, key_hint=key_hint, mark_rotated=True
        )

    def disable_active(self, provider: str) -> DeploymentCredential:
        return self._set_active_status(provider, CredentialStatus.DISABLED)

    def revoke_active(self, provider: str) -> DeploymentCredential:
        return self._set_active_status(provider, CredentialStatus.REVOKED)

    def get_active(self, provider: str) -> DeploymentCredential | None:
        with vault_connection(self._path, write=False) as connection:
            row = connection.execute(
                "SELECT * FROM deployment_ai_credentials "
                "WHERE provider = ? AND status = ?",
                (provider, CredentialStatus.ACTIVE.value),
            ).fetchone()
        return None if row is None else deployment_metadata_from_row(row)

    def get(self, credential_id: str) -> DeploymentCredential | None:
        with vault_connection(self._path, write=False) as connection:
            row = connection.execute(
                "SELECT * FROM deployment_ai_credentials WHERE id = ?",
                (credential_id,),
            ).fetchone()
        return None if row is None else deployment_metadata_from_row(row)

    def list(self) -> tuple[DeploymentCredential, ...]:
        with vault_connection(self._path, write=False) as connection:
            rows = connection.execute(
                "SELECT * FROM deployment_ai_credentials ORDER BY created_at, id"
            ).fetchall()
        return tuple(deployment_metadata_from_row(row) for row in rows)

    def _rewrite_active_secret(
        self,
        provider: str,
        plaintext_secret: str,
        *,
        key_hint: str,
        mark_rotated: bool,
    ) -> DeploymentCredential:
        active = self.get_active(provider)
        if active is None:
            raise CredentialNotFoundError("active credential not found")
        envelope = encrypt_deployment_secret(
            self._crypto,
            plaintext_secret,
            credential_id=active.credential_id,
            provider=provider,
        )
        now = now_iso()
        rotated_at = now if mark_rotated else active.rotated_at
        with vault_connection(self._path, write=True) as connection:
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
                        key_hint,
                        now,
                        rotated_at,
                        provider,
                        CredentialStatus.ACTIVE.value,
                        active.credential_id,
                    ),
                )
            except sqlite3.Error as error:
                raise CredentialVaultStoreError(
                    "could not update deployment credential secret"
                ) from error
            if cursor.rowcount != 1:
                raise CredentialNotFoundError("active credential not found")
        metadata = self.get(active.credential_id)
        if metadata is None:
            raise CredentialVaultStoreError(
                "deployment credential update did not persist"
            )
        return metadata

    def _set_active_status(
        self, provider: str, status: CredentialStatus
    ) -> DeploymentCredential:
        now = now_iso()
        with vault_connection(self._path, write=True) as connection:
            try:
                cursor = connection.execute(
                    "UPDATE deployment_ai_credentials SET status = ?, updated_at = ? "
                    "WHERE provider = ? AND status = ?",
                    (
                        status.value,
                        now,
                        provider,
                        CredentialStatus.ACTIVE.value,
                    ),
                )
            except sqlite3.Error as error:
                raise CredentialVaultStoreError(
                    "could not update deployment credential status"
                ) from error
            if cursor.rowcount != 1:
                raise CredentialNotFoundError("active credential not found")
            row = connection.execute(
                "SELECT * FROM deployment_ai_credentials "
                "WHERE provider = ? AND status = ? "
                "ORDER BY updated_at DESC, id DESC LIMIT 1",
                (provider, status.value),
            ).fetchone()
        if row is None:
            raise CredentialVaultStoreError(
                "deployment credential status update did not persist"
            )
        return deployment_metadata_from_row(row)
