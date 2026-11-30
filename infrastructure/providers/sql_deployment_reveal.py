"""SQLite DeploymentCredentialSecretReveal adapter (#520)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from domain.providers.credentials import CredentialStatus
from domain.providers.errors import (
    CredentialInactiveError,
    CredentialNotFoundError,
    ProfileCredentialError,
)
from infrastructure.providers._vault import (
    CredentialVaultStoreError,
    decrypt_deployment_secret,
    ensure_migrations,
    require_crypto,
    vault_connection,
)
from infrastructure.providers.secret_crypto import SecretCrypto, SecretCryptoError


class SqlDeploymentCredentialSecretReveal:
    """Decrypt deployment credentials by exact id for the provider-call boundary."""

    def __init__(self, path: Path, *, crypto: SecretCrypto | None = None) -> None:
        self._path = path
        self._crypto = require_crypto(crypto)
        ensure_migrations(path)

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
                    "SELECT id, provider, status, encrypted_secret, nonce, "
                    "encryption_key_version FROM deployment_ai_credentials "
                    "WHERE id = ?",
                    (known_id,),
                ).fetchone()
            except sqlite3.Error as error:
                raise CredentialVaultStoreError(
                    "could not read deployment credential secret"
                ) from error
        if row is None:
            raise CredentialNotFoundError("credential not found")
        if row["provider"] != expected:
            raise ProfileCredentialError("credential provider mismatch")
        if row["status"] != CredentialStatus.ACTIVE.value:
            raise CredentialInactiveError("credential is not active")
        try:
            return decrypt_deployment_secret(
                self._crypto,
                ciphertext=bytes(row["encrypted_secret"]),
                nonce=bytes(row["nonce"]),
                key_version=int(row["encryption_key_version"]),
                credential_id=row["id"],
                provider=row["provider"],
            )
        except SecretCryptoError as error:
            raise CredentialVaultStoreError(
                "could not decrypt deployment credential secret"
            ) from error
