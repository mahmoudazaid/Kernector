"""Settings-driven wiring for env → deployment Jira OAuth app migration (#570)."""

from __future__ import annotations

from application.jira.migrate_env_jira_oauth import (
    EnvJiraOAuthEditionInput,
    EnvJiraOAuthMigrationInput,
    MigrateEnvJiraOAuthResult,
    MigrateEnvJiraOAuthToDeployment,
)
from composition.providers.stores import build_deployment_credential_store
from infrastructure.config import Settings
from infrastructure.connectors.jira.sql_oauth_apps import SqlJiraOAuthAppStore


def _frontend_redirect_fallback(settings: Settings) -> str:
    """Match Hub ``_hub_redirect`` when ``JIRA_OAUTH_FRONTEND_REDIRECT`` is unset."""
    explicit = settings.jira_oauth.frontend_redirect
    if explicit:
        return explicit
    origin = (
        settings.http.cors_origins[0]
        if settings.http.cors_origins
        else "http://localhost:3000"
    )
    return f"{origin.rstrip('/')}/documents"


def _edition_from_cloud(settings: Settings) -> EnvJiraOAuthEditionInput | None:
    oauth = settings.jira_oauth
    if not (oauth.client_id or oauth.client_secret or oauth.redirect_uri):
        return None
    return EnvJiraOAuthEditionInput(
        client_id=oauth.client_id,
        client_secret=oauth.client_secret,
        redirect_uri=oauth.redirect_uri,
        frontend_redirect=_frontend_redirect_fallback(settings),
    )


def _edition_from_dc(settings: Settings) -> EnvJiraOAuthEditionInput | None:
    dc = settings.jira_data_center
    if dc is None or dc.oauth is None:
        # Partial DC oauth env is not modeled as a partial settings object today
        # (all-or-none at load). Treat absent oauth as unset.
        return None
    return EnvJiraOAuthEditionInput(
        client_id=dc.oauth.client_id,
        client_secret=dc.oauth.client_secret,
        redirect_uri=dc.oauth.redirect_uri,
        frontend_redirect=_frontend_redirect_fallback(settings),
    )


def migrate_env_jira_oauth_from_settings(settings: Settings) -> MigrateEnvJiraOAuthResult:
    """Gap-fill env Jira OAuth app settings into the deployment store."""
    path = settings.document_catalog.sql_path
    if path is None:
        from application.errors import ConfigurationError

        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is blank; unset it to use the "
            "data/catalog/catalog.sqlite default"
        )
    vault = settings.credential_vault
    vault_configured = vault.master_key is not None and vault.key_version is not None
    apps = SqlJiraOAuthAppStore(path)
    credentials = build_deployment_credential_store(settings)
    return MigrateEnvJiraOAuthToDeployment(
        app_store=apps,
        credential_store=credentials,
    ).execute(
        EnvJiraOAuthMigrationInput(
            vault_configured=vault_configured,
            cloud=_edition_from_cloud(settings),
            data_center=_edition_from_dc(settings),
        )
    )
