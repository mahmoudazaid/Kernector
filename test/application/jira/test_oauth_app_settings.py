"""Deployment Jira OAuth app upsert/resolve (#570 seam 1)."""

from __future__ import annotations

from dataclasses import astuple
from pathlib import Path

import pytest

from application.errors import JiraOAuthAppNotConfiguredError
from application.jira.oauth_app_settings import (
    UpsertJiraOAuthAppRequest,
    UpsertJiraOAuthAppSettings,
    get_safe_jira_oauth_app_view,
    list_safe_jira_oauth_app_views,
    resolve_jira_oauth_app,
)
from domain.providers.credentials import key_hint_for_secret, new_credential_id
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_reveal import (
    SqlDeploymentCredentialSecretReveal,
)
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore
from infrastructure.connectors.jira.sql_oauth_apps import SqlJiraOAuthAppStore


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x44" * 32, key_version=1)


@pytest.fixture
def catalog_path(tmp_path: Path) -> Path:
    return tmp_path / "catalog.sqlite"


@pytest.fixture
def stores(catalog_path: Path):
    crypto = _crypto()
    credentials = SqlDeploymentCredentialStore(catalog_path, crypto=crypto)
    reveal = SqlDeploymentCredentialSecretReveal(catalog_path, crypto=crypto)
    apps = SqlJiraOAuthAppStore(catalog_path)
    return apps, credentials, reveal


def test_upsert_and_safe_read_hide_secret(stores) -> None:
    apps, credentials, reveal = stores
    secret = "cloud-client-secret-value"
    upsert = UpsertJiraOAuthAppSettings(
        app_store=apps, credential_store=credentials, reveal=reveal
    )
    view = upsert(
        UpsertJiraOAuthAppRequest(
            edition="cloud",
            client_id="cloud-id",
            redirect_uri="https://app.example/api/v1/connectors/jira/oauth/callback",
            frontend_redirect="https://app.example/documents",
            client_secret=secret,
            actor_user_id="usr_admin",
        )
    )
    assert view.complete is True
    assert view.credential_key_hint == key_hint_for_secret(secret)
    assert secret not in repr(view)
    assert secret not in " ".join(str(p) for p in astuple(view))
    listed = list_safe_jira_oauth_app_views(apps, credentials)
    assert {card.edition for card in listed} == {"cloud", "data_center"}
    cloud = get_safe_jira_oauth_app_view(apps, credentials, edition="cloud")
    assert cloud.complete is True
    dc = get_safe_jira_oauth_app_view(apps, credentials, edition="data_center")
    assert dc.complete is False
    assert dc.credential_status == "missing"


def test_resolve_returns_secret_for_gateway_and_fails_when_incomplete(stores) -> None:
    apps, credentials, reveal = stores
    upsert = UpsertJiraOAuthAppSettings(
        app_store=apps, credential_store=credentials, reveal=reveal
    )
    upsert(
        UpsertJiraOAuthAppRequest(
            edition="data_center",
            client_id="dc-id",
            redirect_uri="https://app.example/api/v1/connectors/jira/oauth/callback",
            frontend_redirect="https://app.example/documents",
            client_secret="dc-client-secret-value",
            actor_user_id="usr_admin",
        )
    )
    resolved = resolve_jira_oauth_app(
        apps, reveal, edition="data_center"
    )
    assert resolved.client_id == "dc-id"
    assert resolved.client_secret == "dc-client-secret-value"
    assert "dc-client-secret-value" not in repr(resolved)
    with pytest.raises(JiraOAuthAppNotConfiguredError):
        resolve_jira_oauth_app(apps, reveal, edition="cloud")


def test_omit_secret_on_update_keeps_existing(stores) -> None:
    apps, credentials, reveal = stores
    upsert = UpsertJiraOAuthAppSettings(
        app_store=apps, credential_store=credentials, reveal=reveal
    )
    upsert(
        UpsertJiraOAuthAppRequest(
            edition="cloud",
            client_id="cloud-id",
            redirect_uri="https://app.example/cb",
            frontend_redirect="https://app.example/docs",
            client_secret="original-secret-value-xx",
            actor_user_id="usr_admin",
        )
    )
    upsert(
        UpsertJiraOAuthAppRequest(
            edition="cloud",
            client_id="cloud-id-2",
            redirect_uri="https://app.example/cb2",
            frontend_redirect="https://app.example/docs2",
            client_secret=None,
            actor_user_id="usr_admin",
        )
    )
    resolved = resolve_jira_oauth_app(apps, reveal, edition="cloud")
    assert resolved.client_id == "cloud-id-2"
    assert resolved.client_secret == "original-secret-value-xx"
    assert resolved.redirect_uri == "https://app.example/cb2"


def test_create_without_secret_rejected(stores) -> None:
    apps, credentials, reveal = stores
    upsert = UpsertJiraOAuthAppSettings(
        app_store=apps, credential_store=credentials, reveal=reveal
    )
    with pytest.raises(Exception):
        upsert(
            UpsertJiraOAuthAppRequest(
                edition="cloud",
                client_id="cloud-id",
                redirect_uri="https://app.example/cb",
                frontend_redirect="https://app.example/docs",
                client_secret=None,
                actor_user_id="usr_admin",
            )
        )
    assert get_safe_jira_oauth_app_view(apps, credentials, edition="cloud").complete is False
