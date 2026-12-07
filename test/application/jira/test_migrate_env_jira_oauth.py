"""One-shot env → deployment Jira OAuth app migrate (#570 seam 2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.jira.migrate_env_jira_oauth import (
    EnvJiraOAuthMigrationInput,
    EnvJiraOAuthEditionInput,
    MigrateEnvJiraOAuthToDeployment,
)
from application.jira.oauth_app_settings import (
    UpsertJiraOAuthAppRequest,
    UpsertJiraOAuthAppSettings,
    get_safe_jira_oauth_app_view,
    resolve_jira_oauth_app,
)
from infrastructure.connectors.jira.sql_oauth_apps import SqlJiraOAuthAppStore
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_reveal import (
    SqlDeploymentCredentialSecretReveal,
)
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x55" * 32, key_version=1)


@pytest.fixture
def stores(tmp_path: Path):
    path = tmp_path / "catalog.sqlite"
    crypto = _crypto()
    apps = SqlJiraOAuthAppStore(path)
    credentials = SqlDeploymentCredentialStore(path, crypto=crypto)
    reveal = SqlDeploymentCredentialSecretReveal(path, crypto=crypto)
    return apps, credentials, reveal


def _full_cloud() -> EnvJiraOAuthEditionInput:
    return EnvJiraOAuthEditionInput(
        client_id="env-cloud-id",
        client_secret="env-cloud-secret-value",
        redirect_uri="https://app.example/cb",
        frontend_redirect="https://app.example/docs",
    )


def _full_dc() -> EnvJiraOAuthEditionInput:
    return EnvJiraOAuthEditionInput(
        client_id="env-dc-id",
        client_secret="env-dc-secret-value",
        redirect_uri="https://app.example/dc-cb",
        frontend_redirect="https://app.example/docs",
    )


def test_migrate_inserts_complete_env_editions(stores) -> None:
    apps, credentials, reveal = stores
    result = MigrateEnvJiraOAuthToDeployment(
        app_store=apps, credential_store=credentials
    ).execute(
        EnvJiraOAuthMigrationInput(
            vault_configured=True,
            cloud=_full_cloud(),
            data_center=_full_dc(),
        )
    )
    assert result.cloud_inserted is True
    assert result.data_center_inserted is True
    assert resolve_jira_oauth_app(apps, reveal, edition="cloud").client_id == "env-cloud-id"
    assert (
        resolve_jira_oauth_app(apps, reveal, edition="data_center").client_secret
        == "env-dc-secret-value"
    )


def test_partial_env_skips_edition_without_half_row(stores) -> None:
    apps, credentials, reveal = stores
    result = MigrateEnvJiraOAuthToDeployment(
        app_store=apps, credential_store=credentials
    ).execute(
        EnvJiraOAuthMigrationInput(
            vault_configured=True,
            cloud=EnvJiraOAuthEditionInput(
                client_id="only-id",
                client_secret=None,
                redirect_uri="https://app.example/cb",
                frontend_redirect="https://app.example/docs",
            ),
            data_center=None,
        )
    )
    assert result.cloud_inserted is False
    assert "cloud" in (result.cloud_skip_reason or "")
    assert apps.get("cloud") is None
    assert get_safe_jira_oauth_app_view(apps, credentials, edition="cloud").complete is False


def test_rerun_does_not_overwrite_saved_settings_or_secrets(stores) -> None:
    apps, credentials, reveal = stores
    UpsertJiraOAuthAppSettings(
        app_store=apps, credential_store=credentials, reveal=reveal
    )(
        UpsertJiraOAuthAppRequest(
            edition="cloud",
            client_id="saved-id",
            redirect_uri="https://saved.example/cb",
            frontend_redirect="https://saved.example/docs",
            client_secret="saved-secret-value-xx",
            actor_user_id="usr_admin",
        )
    )
    result = MigrateEnvJiraOAuthToDeployment(
        app_store=apps, credential_store=credentials
    ).execute(
        EnvJiraOAuthMigrationInput(
            vault_configured=True,
            cloud=_full_cloud(),
            data_center=None,
        )
    )
    assert result.cloud_inserted is False
    assert result.cloud_skip_reason is not None
    resolved = resolve_jira_oauth_app(apps, reveal, edition="cloud")
    assert resolved.client_id == "saved-id"
    assert resolved.client_secret == "saved-secret-value-xx"


def test_vault_not_configured_skips(stores) -> None:
    apps, credentials, _reveal = stores
    result = MigrateEnvJiraOAuthToDeployment(
        app_store=apps, credential_store=credentials
    ).execute(
        EnvJiraOAuthMigrationInput(
            vault_configured=False,
            cloud=_full_cloud(),
            data_center=_full_dc(),
        )
    )
    assert result.skipped is True
    assert apps.get("cloud") is None


def test_retry_links_existing_vault_without_rotating_secret(stores) -> None:
    """Simulate vault write succeeded then config failed; retry must not rotate."""
    from application.jira.oauth_app_settings import oauth_credential_provider
    from domain.providers.credentials import key_hint_for_secret, new_credential_id

    apps, credentials, reveal = stores
    secret = "orphan-vault-secret-value"
    credential_id = new_credential_id()
    credentials.insert_active(
        credential_id=credential_id,
        provider=oauth_credential_provider("cloud"),
        plaintext_secret=secret,
        key_hint=key_hint_for_secret(secret),
        created_by="system:migrate-env-jira-oauth",
    )
    assert apps.get("cloud") is None
    result = MigrateEnvJiraOAuthToDeployment(
        app_store=apps, credential_store=credentials
    ).execute(
        EnvJiraOAuthMigrationInput(
            vault_configured=True,
            cloud=EnvJiraOAuthEditionInput(
                client_id="env-cloud-id",
                client_secret="different-env-secret-value",
                redirect_uri="https://app.example/cb",
                frontend_redirect="https://app.example/docs",
            ),
            data_center=None,
        )
    )
    assert result.cloud_inserted is True
    resolved = resolve_jira_oauth_app(apps, reveal, edition="cloud")
    assert resolved.client_secret == secret
    assert resolved.client_id == "env-cloud-id"
