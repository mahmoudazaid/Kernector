"""Composition helpers for deployment Jira OAuth application settings (#570)."""

from __future__ import annotations

from pathlib import Path

from application.errors import ConfigurationError, JiraOAuthAppNotConfiguredError
from application.jira.oauth_app_settings import (
    get_safe_jira_oauth_app_view,
    oauth_credential_provider,
    resolve_jira_oauth_app,
)
from domain.jira.oauth_app import JiraOAuthAppEdition, ResolvedJiraOAuthApp
from infrastructure.config import (
    JiraDataCenterOAuthSettings,
    JiraOAuthSettings,
    Settings,
)
from infrastructure.connectors.jira.sql_oauth_apps import SqlJiraOAuthAppStore
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_reveal import (
    SqlDeploymentCredentialSecretReveal,
)
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore

__all__ = [
    "build_jira_oauth_app_stores",
    "catalog_path_for_jira_oauth_apps",
    "cloud_oauth_settings_from_resolved",
    "dc_oauth_settings_from_resolved",
    "deployment_jira_oauth_ready",
    "require_deployment_jira_oauth_app",
    "secret_crypto_for_jira_oauth_apps",
    "try_deployment_frontend_redirect",
]


def build_jira_oauth_app_stores(settings: Settings) -> tuple[
    SqlJiraOAuthAppStore,
    SqlDeploymentCredentialStore,
    SqlDeploymentCredentialSecretReveal,
]:
    """Build deployment OAuth app store, credential store, and secret reveal."""
    from composition.providers.stores import build_deployment_credential_store

    path = catalog_path_for_jira_oauth_apps(settings)
    apps = SqlJiraOAuthAppStore(path)
    credentials = build_deployment_credential_store(settings)
    reveal = SqlDeploymentCredentialSecretReveal(
        path, crypto=secret_crypto_for_jira_oauth_apps(settings)
    )
    return apps, credentials, reveal


def catalog_path_for_jira_oauth_apps(settings: Settings) -> Path:
    path = settings.document_catalog.sql_path
    if path is None:
        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is blank; unset it to use the "
            "data/catalog/catalog.sqlite default"
        )
    return path


def secret_crypto_for_jira_oauth_apps(settings: Settings) -> SecretCrypto:
    vault = settings.credential_vault
    if vault.master_key is None or vault.key_version is None:
        raise ConfigurationError("credential vault master key is required")
    return SecretCrypto(master_key=vault.master_key, key_version=vault.key_version)


def deployment_jira_oauth_ready(
    settings: Settings,
    *,
    edition: JiraOAuthAppEdition,
    app_store: SqlJiraOAuthAppStore | None = None,
    credential_store: SqlDeploymentCredentialStore | None = None,
) -> bool:
    """True when the edition's deployment OAuth app is complete (DB-only)."""
    try:
        path = catalog_path_for_jira_oauth_apps(settings)
        crypto = secret_crypto_for_jira_oauth_apps(settings)
    except ConfigurationError:
        return False
    apps = app_store if app_store is not None else SqlJiraOAuthAppStore(path)
    creds = (
        credential_store
        if credential_store is not None
        else SqlDeploymentCredentialStore(path, crypto=crypto)
    )
    return get_safe_jira_oauth_app_view(apps, creds, edition=edition).complete


def require_deployment_jira_oauth_app(
    settings: Settings,
    *,
    edition: JiraOAuthAppEdition,
    app_store: SqlJiraOAuthAppStore | None = None,
    reveal: SqlDeploymentCredentialSecretReveal | None = None,
) -> ResolvedJiraOAuthApp:
    """Resolve DB-backed OAuth app settings or raise ``JiraOAuthAppNotConfiguredError``."""
    path = catalog_path_for_jira_oauth_apps(settings)
    apps = app_store if app_store is not None else SqlJiraOAuthAppStore(path)
    secret_reveal = (
        reveal
        if reveal is not None
        else SqlDeploymentCredentialSecretReveal(
            path, crypto=secret_crypto_for_jira_oauth_apps(settings)
        )
    )
    try:
        return resolve_jira_oauth_app(apps, secret_reveal, edition=edition)
    except JiraOAuthAppNotConfiguredError:
        raise
    except Exception as error:
        raise JiraOAuthAppNotConfiguredError(
            "Configure the Jira OAuth application in System Settings before continuing."
        ) from error


def cloud_oauth_settings_from_resolved(
    app: ResolvedJiraOAuthApp,
    *,
    settings: Settings,
) -> JiraOAuthSettings:
    """Materialize Cloud gateway settings from the DB-resolved app (no env client fields)."""
    legacy = settings.jira_oauth
    return JiraOAuthSettings(
        client_id=app.client_id,
        client_secret=app.client_secret,
        redirect_uri=app.redirect_uri,
        frontend_redirect=app.frontend_redirect,
        token_path=legacy.token_path,
        state_path=legacy.state_path,
        state_ttl_seconds=legacy.state_ttl_seconds,
    )


def dc_oauth_settings_from_resolved(
    app: ResolvedJiraOAuthApp,
) -> JiraDataCenterOAuthSettings:
    """Materialize Data Center gateway settings from the DB-resolved app."""
    return JiraDataCenterOAuthSettings(
        client_id=app.client_id,
        client_secret=app.client_secret,
        redirect_uri=app.redirect_uri,
    )


def try_deployment_frontend_redirect(
    settings: Settings,
    *,
    edition: JiraOAuthAppEdition,
) -> str | None:
    """Return stored frontend redirect when the edition app is complete; else None."""
    try:
        path = catalog_path_for_jira_oauth_apps(settings)
        crypto = secret_crypto_for_jira_oauth_apps(settings)
    except ConfigurationError:
        return None
    apps = SqlJiraOAuthAppStore(path)
    creds = SqlDeploymentCredentialStore(path, crypto=crypto)
    view = get_safe_jira_oauth_app_view(apps, creds, edition=edition)
    if not view.complete:
        return None
    return view.frontend_redirect


# Silence unused in type checkers when providers only used via string constants.
_ = oauth_credential_provider
