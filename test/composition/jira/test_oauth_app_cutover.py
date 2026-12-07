"""DB-only deployment OAuth resolve at named Hub entry points (#570 cutover)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from composition.jira.cloud import complete_jira_oauth, start_jira_oauth
from composition.jira.data_center_hub import (
    bound_hub_credential_store,
    submit_hub_pat,
)
from infrastructure.config import (
    JiraDataCenterOAuthSettings,
    JiraDataCenterSettings,
    JiraOAuthSettings,
    load_settings,
)
from infrastructure.providers.secret_crypto import SecretCrypto
from test.composition.jira.jira_fakes import (
    DEFAULT_WORKSPACE_ID,
    FakeDataCenterClient,
    dc_settings,
    jira_settings,
    seed_deployment_oauth_app,
    seed_workspace_edition,
    stores,
)


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x42" * 32, key_version=1)


def test_cloud_start_uses_stored_client_when_env_disagrees(tmp_path: Path) -> None:
    settings = jira_settings(load_settings(), tmp_path)
    settings = replace(
        settings,
        jira_oauth=replace(
            settings.jira_oauth,
            client_id="env-cloud-id-must-not-win",
            client_secret="env-cloud-secret-must-not-win",
            redirect_uri="https://env.example/callback",
        ),
    )
    states, _ = stores(settings)
    url = start_jira_oauth(
        settings, user_id="usr_a", workspace_id=DEFAULT_WORKSPACE_ID, state_store=states
    )
    query = parse_qs(urlsplit(url).query)
    assert query["client_id"] == ["client-id"]
    assert query["redirect_uri"] == [
        "http://127.0.0.1:8000/api/v1/connectors/jira/oauth/callback"
    ]


def test_cloud_start_fails_closed_when_store_incomplete_even_if_env_complete(
    tmp_path: Path,
) -> None:
    settings = jira_settings(load_settings(), tmp_path, seed_oauth=False)
    assert settings.jira_oauth.client_id == "client-id"
    assert start_jira_oauth(
        settings, user_id="usr_a", workspace_id=DEFAULT_WORKSPACE_ID
    ).endswith("jira=unconfigured")


def test_cloud_callback_redirect_uses_stored_frontend_redirect(
    tmp_path: Path,
) -> None:
    settings = jira_settings(load_settings(), tmp_path, seed_oauth=False)
    seed_deployment_oauth_app(
        settings,
        edition="cloud",
        client_id="db-client",
        client_secret="db-secret-value-xx",
        redirect_uri="https://api.example/callback",
        frontend_redirect="https://hub.example.com/documents",
    )
    settings = replace(
        settings,
        jira_oauth=replace(
            settings.jira_oauth,
            client_id=None,
            client_secret=None,
            redirect_uri=None,
            frontend_redirect=None,
        ),
    )
    states, _ = stores(settings)
    state = states.issue(user_id="usr_a", workspace_id=DEFAULT_WORKSPACE_ID)
    location = complete_jira_oauth(
        settings,
        state=state,
        code=None,
        error="access_denied",
        user_id="usr_a",
        workspace_id=DEFAULT_WORKSPACE_ID,
        state_store=states,
    )
    assert location.startswith("https://hub.example.com/documents")
    assert location.endswith("jira=denied")


def test_dc_start_uses_stored_client_when_env_disagrees(tmp_path: Path) -> None:
    settings = dc_settings(load_settings(), tmp_path, token=None)
    settings = replace(
        settings,
        jira_data_center=JiraDataCenterSettings(
            base_url="https://jira.example.com/jira",
            oauth=JiraDataCenterOAuthSettings(
                client_id="env-dc-id-must-not-win",
                client_secret="env-dc-secret-must-not-win",
                redirect_uri="https://env.example/dc-callback",
            ),
            state_path=tmp_path / "jira-dc-connection.json",
        ),
    )
    url = start_jira_oauth(
        settings, user_id="usr_a", workspace_id=DEFAULT_WORKSPACE_ID
    )
    query = parse_qs(urlsplit(url).query)
    assert query["client_id"] == ["dc-client"]
    assert "env-dc-id-must-not-win" not in url


def test_dc_start_fails_closed_when_store_incomplete_even_if_env_complete(
    tmp_path: Path,
) -> None:
    settings = dc_settings(load_settings(), tmp_path, token=None)
    settings = replace(
        settings,
        document_catalog=replace(
            settings.document_catalog, sql_path=tmp_path / "empty-dc.sqlite"
        ),
        jira_data_center=JiraDataCenterSettings(
            base_url="https://jira.example.com/jira",
            oauth=JiraDataCenterOAuthSettings(
                client_id="env-dc-id",
                client_secret="env-dc-secret",
                redirect_uri="https://env.example/dc-callback",
            ),
            state_path=tmp_path / "jira-dc-connection.json",
        ),
        jira_oauth=JiraOAuthSettings(
            frontend_redirect="http://localhost:3000/documents",
            token_path=tmp_path / "jira-oauth-connection.json",
            state_path=tmp_path / "jira-oauth-state.json",
        ),
    )
    seed_workspace_edition(
        settings,
        edition="data_center",
        base_url="https://jira.example.com/jira",
        url_provenance="hub_admin",
    )
    assert start_jira_oauth(
        settings, user_id="usr_a", workspace_id=DEFAULT_WORKSPACE_ID
    ).endswith("jira=unconfigured")


def test_dc_pat_connect_works_with_incomplete_oauth_app(tmp_path: Path) -> None:
    settings = dc_settings(load_settings(), tmp_path, token=None)
    settings = replace(
        settings,
        document_catalog=replace(
            settings.document_catalog, sql_path=tmp_path / "pat-only.sqlite"
        ),
    )
    seed_workspace_edition(
        settings,
        edition="data_center",
        base_url="https://jira.example.com/jira",
        url_provenance="hub_admin",
    )
    client = FakeDataCenterClient()
    view = submit_hub_pat(
        settings,
        workspace_id=DEFAULT_WORKSPACE_ID,
        pat="pat-independent-of-oauth-app",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    assert view.has_secret is True
    secrets = bound_hub_credential_store(
        settings, workspace_id=DEFAULT_WORKSPACE_ID, crypto=_crypto()
    ).reveal()
    assert secrets is not None
    assert secrets.pat == "pat-independent-of-oauth-app"
