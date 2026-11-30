"""SQLite CredentialSecretReveal adapter (#461/#464).

Distinct from ``SqlCredentialStore``; shares only private vault helpers.
Reveal binds to an exact credential id and revalidates workspace, provider,
and active status so profile materialization cannot follow a rotated
active-by-provider secret.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from domain.providers.credentials import CredentialStatus
from domain.providers.errors import (
    CredentialInactiveError,
    CredentialNotFoundError,
    ProfileCredentialError,
)
from infrastructure.catalog.workspace import require_workspace_id
from infrastructure.providers._vault import (
    CredentialVaultStoreError,
    decrypt_secret,
    ensure_migrations,
    require_crypto,
    vault_connection,
)
from infrastructure.providers.secret_crypto import SecretCrypto, SecretCryptoError


class SqlCredentialSecretReveal:
    """Decrypt workspace credentials by exact id for the provider-call boundary."""

    def __init__(
        self,
        path: Path,
        workspace_id: str,
        *,
        crypto: SecretCrypto | None = None,
    ) -> None:
        self._workspace_id = require_workspace_id(workspace_id)
        self._path = path
        self._crypto = require_crypto(crypto)
        ensure_migrations(path)

    @property
    def workspace_id(self) -> str:
        return self._workspace_id

    def reveal_credential(
        self, credential_id: str, *, expected_provider: str
    ) -> str:
        known_id = credential_id.strip()
        if not known_id:
            raise CredentialNotFoundError("credential not found")
        expected = expected_provider.strip().lower()
        if not expected:
            raise ProfileCredentialError("credential provider mismatch")
        with vault_connection(self._path, write=False) as connection:
            try:
                row = connection.execute(
                    "SELECT id, workspace_id, provider, status, encrypted_secret, "
                    "nonce, encryption_key_version FROM workspace_ai_credentials "
                    "WHERE workspace_id = ? AND id = ?",
                    (self._workspace_id, known_id),
                ).fetchone()
            except sqlite3.Error as error:
                raise CredentialVaultStoreError(
                    "could not read credential secret"
                ) from error
        if row is None:
            raise CredentialNotFoundError("credential not found")
        if row["provider"] != expected:
            raise ProfileCredentialError("credential provider mismatch")
        status = row["status"]
        if status != CredentialStatus.ACTIVE.value:
            raise CredentialInactiveError("credential is not active")
        try:
            return decrypt_secret(
                self._crypto,
                ciphertext=bytes(row["encrypted_secret"]),
                nonce=bytes(row["nonce"]),
                key_version=int(row["encryption_key_version"]),
                credential_id=row["id"],
                workspace_id=self._workspace_id,
                provider=row["provider"],
            )
        except SecretCryptoError as error:
            raise CredentialVaultStoreError(
                "could not decrypt credential secret"
            ) from error
