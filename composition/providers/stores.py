"""Workspace-bound and deployment AI store/reveal factories (#464/#521)."""

from __future__ import annotations

from pathlib import Path

from application.errors import ConfigurationError
from domain.providers.credentials import (
    CredentialStatus,
    DeploymentCredential,
    WorkspaceCredential,
)
from domain.providers.errors import ProfileCredentialError
from infrastructure.catalog.workspace import require_workspace_id
from infrastructure.config import Settings
from infrastructure.providers._vault import (
    deployment_metadata_from_row,
    ensure_migrations,
    metadata_from_row,
    vault_connection,
)
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_reveal import (
    SqlDeploymentCredentialSecretReveal,
)
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore
from infrastructure.providers.sql_profiles import SqlProfileStore
from infrastructure.providers.sql_reveal import SqlCredentialSecretReveal
from infrastructure.providers.sql_store import SqlCredentialStore
from infrastructure.providers.sql_system_ai import SqlSystemAiConfigurationStore


class UnavailableCredentialReveal:
    """Fail closed when vault crypto is not configured for this process."""

    def reveal_credential(
        self, credential_id: str, *, expected_provider: str
    ) -> str:
        del credential_id, expected_provider
        raise ProfileCredentialError("credential vault is not configured")


class MetadataOnlyCredentialStore:
    """Read credential metadata without decrypt capability (env-fallback bootstrap)."""

    def __init__(self, path: Path, workspace_id: str) -> None:
        self._path = path
        self._workspace_id = require_workspace_id(workspace_id)
        ensure_migrations(path)

    def insert_active(self, **kwargs):  # pragma: no cover - writes require vault
        raise ProfileCredentialError("credential vault is not configured")

    def replace_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise ProfileCredentialError("credential vault is not configured")

    def rotate_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise ProfileCredentialError("credential vault is not configured")

    def disable_active(self, provider: str):  # pragma: no cover
        del provider
        raise ProfileCredentialError("credential vault is not configured")

    def revoke_active(self, provider: str):  # pragma: no cover
        del provider
        raise ProfileCredentialError("credential vault is not configured")

    def get_active(self, provider: str) -> WorkspaceCredential | None:
        with vault_connection(self._path, write=False) as connection:
            row = connection.execute(
                "SELECT * FROM workspace_ai_credentials "
                "WHERE workspace_id = ? AND provider = ? AND status = ?",
                (
                    self._workspace_id,
                    provider,
                    CredentialStatus.ACTIVE.value,
                ),
            ).fetchone()
        return None if row is None else metadata_from_row(row)

    def get(self, credential_id: str) -> WorkspaceCredential | None:
        with vault_connection(self._path, write=False) as connection:
            row = connection.execute(
                "SELECT * FROM workspace_ai_credentials "
                "WHERE workspace_id = ? AND id = ?",
                (self._workspace_id, credential_id),
            ).fetchone()
        return None if row is None else metadata_from_row(row)

    def list(self) -> tuple[WorkspaceCredential, ...]:
        with vault_connection(self._path, write=False) as connection:
            rows = connection.execute(
                "SELECT * FROM workspace_ai_credentials "
                "WHERE workspace_id = ? ORDER BY created_at, id",
                (self._workspace_id,),
            ).fetchall()
        return tuple(metadata_from_row(row) for row in rows)


def require_catalog_sql_path(settings: Settings) -> Path:
    path = settings.document_catalog.sql_path
    if path is None:
        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is required for workspace AI profiles."
        )
    return path


def build_profile_store(settings: Settings, workspace_id: str) -> SqlProfileStore:
    return SqlProfileStore(require_catalog_sql_path(settings), workspace_id)


def build_credential_store(settings: Settings, workspace_id: str):
    path = require_catalog_sql_path(settings)
    crypto = _crypto_from_settings(settings)
    if crypto is None:
        return MetadataOnlyCredentialStore(path, workspace_id)
    return SqlCredentialStore(path, workspace_id, crypto=crypto)


def build_credential_reveal(settings: Settings, workspace_id: str):
    path = require_catalog_sql_path(settings)
    crypto = _crypto_from_settings(settings)
    if crypto is None:
        return UnavailableCredentialReveal()
    return SqlCredentialSecretReveal(path, workspace_id, crypto=crypto)


class UnavailableDeploymentCredentialReveal:
    """Fail closed when vault crypto is not configured for deployment reveal."""

    def reveal_credential(
        self, credential_id: str, *, expected_provider: str
    ) -> str:
        del credential_id, expected_provider
        raise ProfileCredentialError("credential vault is not configured")


class MetadataOnlyDeploymentCredentialStore:
    """Read deployment credential metadata without decrypt capability."""

    def __init__(self, path: Path) -> None:
        self._path = path
        ensure_migrations(path)

    def insert_active(self, **kwargs):  # pragma: no cover
        raise ProfileCredentialError("credential vault is not configured")

    def replace_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise ProfileCredentialError("credential vault is not configured")

    def rotate_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise ProfileCredentialError("credential vault is not configured")

    def disable_active(self, provider: str):  # pragma: no cover
        del provider
        raise ProfileCredentialError("credential vault is not configured")

    def revoke_active(self, provider: str):  # pragma: no cover
        del provider
        raise ProfileCredentialError("credential vault is not configured")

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
                "SELECT * FROM deployment_ai_credentials "
                "ORDER BY created_at, id"
            ).fetchall()
        return tuple(deployment_metadata_from_row(row) for row in rows)


def build_system_ai_config_store(settings: Settings) -> SqlSystemAiConfigurationStore:
    return SqlSystemAiConfigurationStore(require_catalog_sql_path(settings))


def build_deployment_credential_store(settings: Settings):
    path = require_catalog_sql_path(settings)
    crypto = _crypto_from_settings(settings)
    if crypto is None:
        return MetadataOnlyDeploymentCredentialStore(path)
    return SqlDeploymentCredentialStore(path, crypto=crypto)


def build_deployment_credential_reveal(settings: Settings):
    path = require_catalog_sql_path(settings)
    crypto = _crypto_from_settings(settings)
    if crypto is None:
        return UnavailableDeploymentCredentialReveal()
    return SqlDeploymentCredentialSecretReveal(path, crypto=crypto)


def _crypto_from_settings(settings: Settings) -> SecretCrypto | None:
    vault = settings.credential_vault
    if vault.master_key is None or vault.key_version is None:
        return None
    return SecretCrypto(master_key=vault.master_key, key_version=vault.key_version)
