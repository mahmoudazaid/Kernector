"""Seam 1: build_xray_importer routes from workspace Hub edition (#569)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from application.errors import (
    JiraEditionNotSelectedError,
    JiraSetupRequiredError,
    SourceNotConnectedError,
)
from composition.xray_export.wiring import build_xray_importer
from infrastructure.config import XraySettings, load_settings
from infrastructure.connectors.xray.cloud import XrayCloudImporter
from infrastructure.connectors.xray.server import XrayServerImporter
from test.composition.jira.jira_fakes import (
    ACME,
    DEFAULT_WORKSPACE_ID,
    connection,
    dc_settings,
    jira_settings,
    seed_workspace_edition,
    stores,
)


def _xray_cloud(**overrides: object) -> XraySettings:
    values: dict[str, object] = {
        "deployment": "cloud",
        "project_key": "QA",
        "link_type": "Test",
        "client_id": "xray-client-id",
        "client_secret": "xray-client-secret",
    }
    values.update(overrides)
    return XraySettings(**values)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _reset_cloud_site_pins() -> None:
    from composition.xray_export.wiring import reset_xray_cloud_client_site_bindings

    reset_xray_cloud_client_site_bindings()
    yield
    reset_xray_cloud_client_site_bindings()


def test_data_center_edition_builds_server_importer_from_hub_vault(
    tmp_path: Path,
) -> None:
    settings = dc_settings(load_settings(), tmp_path, token="hub-pat-token")
    settings = replace(
        settings,
        xray=_xray_cloud(),  # process deployment must not override routing
        jira_data_center=replace(
            settings.jira_data_center, token="env-must-not-be-used"
        ),
    )

    importer = build_xray_importer(settings, workspace_id=DEFAULT_WORKSPACE_ID)

    assert isinstance(importer, XrayServerImporter)
    assert importer._base_url == "https://jira.example.com/jira"
    assert "hub-pat-token" in importer._client.headers["Authorization"]
    assert "env-must-not-be-used" not in importer._client.headers["Authorization"]


def test_cloud_edition_builds_cloud_importer_after_site_resolve(
    tmp_path: Path,
) -> None:
    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray_cloud())
    _, grants = stores(settings)
    grants.save(connection(site=ACME, project_keys=("QA",)))

    importer = build_xray_importer(settings, workspace_id=DEFAULT_WORKSPACE_ID)

    assert isinstance(importer, XrayCloudImporter)
    assert importer._project_key == "QA"


def test_missing_edition_raises_typed_error(tmp_path: Path) -> None:
    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray_cloud())
    # jira_settings seeds cloud; clear edition row by saving null via overwrite.
    from domain.jira.workspace_config import WorkspaceJiraConfig
    from infrastructure.connectors.jira.sql_workspace_config import (
        SqlWorkspaceJiraConfigStore,
    )

    path = settings.document_catalog.sql_path
    assert path is not None
    store = SqlWorkspaceJiraConfigStore(path)
    existing = store.get(DEFAULT_WORKSPACE_ID)
    assert existing is not None
    store.save(
        WorkspaceJiraConfig(
            workspace_id=DEFAULT_WORKSPACE_ID,
            edition=None,
            base_url=None,
            url_provenance=None,
            version=existing.version,
        ),
        expected_version=existing.version,
    )

    with pytest.raises(JiraEditionNotSelectedError):
        build_xray_importer(settings, workspace_id=DEFAULT_WORKSPACE_ID)


def test_data_center_without_base_url_raises_setup_required(tmp_path: Path) -> None:
    from types import SimpleNamespace

    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray_cloud())

    class _MissingUrlStore:
        def get(self, workspace_id: str):
            return SimpleNamespace(edition="data_center", base_url=None)

    with pytest.raises(JiraSetupRequiredError):
        build_xray_importer(
            settings,
            workspace_id=DEFAULT_WORKSPACE_ID,
            config_store=_MissingUrlStore(),  # type: ignore[arg-type]
        )


def test_data_center_without_hub_credential_raises_not_connected(
    tmp_path: Path,
) -> None:
    settings = dc_settings(load_settings(), tmp_path, token=None)
    settings = replace(settings, xray=_xray_cloud())
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id=DEFAULT_WORKSPACE_ID,
        base_url="https://jira.example.com/jira",
        url_provenance="hub_admin",
    )

    with pytest.raises(SourceNotConnectedError):
        build_xray_importer(settings, workspace_id=DEFAULT_WORKSPACE_ID)


def test_cloud_without_site_raises_not_connected(tmp_path: Path) -> None:
    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray_cloud())

    with pytest.raises(SourceNotConnectedError):
        build_xray_importer(settings, workspace_id=DEFAULT_WORKSPACE_ID)


def test_xray_disabled_returns_none_without_edition_lookup(tmp_path: Path) -> None:
    settings = replace(jira_settings(load_settings(), tmp_path), xray=XraySettings())

    assert build_xray_importer(settings, workspace_id=DEFAULT_WORKSPACE_ID) is None


def test_cloud_importer_rejects_second_site_for_same_process_client(
    tmp_path: Path,
) -> None:
    from composition.xray_export.wiring import reset_xray_cloud_client_site_bindings
    from test.composition.jira.jira_fakes import BETA

    reset_xray_cloud_client_site_bindings()
    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray_cloud())
    for workspace_id, site in (("ws_a", ACME), ("ws_b", BETA)):
        seed_workspace_edition(settings, edition="cloud", workspace_id=workspace_id)
        _, grants = stores(settings, workspace_id=workspace_id)
        grants.save(connection(site=site, project_keys=("QA",)))

    assert build_xray_importer(settings, workspace_id="ws_a") is not None
    from application.errors import XrayUnauthorizedDestinationError

    with pytest.raises(XrayUnauthorizedDestinationError):
        build_xray_importer(settings, workspace_id="ws_b")
    reset_xray_cloud_client_site_bindings()


def test_data_center_oauth_refreshes_expired_access_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time
    from dataclasses import replace as dc_replace

    from composition.jira.data_center_hub import bound_hub_credential_store
    from domain.jira.data_center_credentials import JiraDataCenterCredential
    from infrastructure.config import (
        CredentialVaultSettings,
        JiraDataCenterOAuthSettings,
    )
    from infrastructure.connectors.jira.data_center import configured_instance_id
    from infrastructure.providers.secret_crypto import SecretCrypto
    from test.composition.jira.jira_fakes import DC_BASE_URL, dc_settings

    crypto = SecretCrypto(master_key=b"\x42" * 32, key_version=1)
    settings = dc_settings(load_settings(), tmp_path, token=None)
    settings = replace(
        settings,
        xray=_xray_cloud(),
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32, key_version=1
        ),
        jira_data_center=dc_replace(
            settings.jira_data_center,  # type: ignore[arg-type]
            oauth=JiraDataCenterOAuthSettings(
                client_id="dc-client",
                client_secret="dc-client-secret",
                redirect_uri="http://127.0.0.1:8000/api/v1/connectors/jira/oauth/callback",
            ),
        ),
    )
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id=DEFAULT_WORKSPACE_ID,
        base_url=DC_BASE_URL,
        url_provenance="hub_admin",
    )
    store = bound_hub_credential_store(
        settings, workspace_id=DEFAULT_WORKSPACE_ID, crypto=crypto
    )
    store.save(
        JiraDataCenterCredential(
            credential_type="oauth",
            configured_instance_id=configured_instance_id(DC_BASE_URL),
            connector_id="jira_dc_conn_oauth",
            access_token="EXPIRED-ACCESS",
            refresh_token="refresh-token",
            pat=None,
            access_token_expires_at=time.time() - 3600,
            account_name="Ada",
            site=None,
            project_keys=("QA",),
            last_synced_at=None,
            last_sync_new=None,
            last_sync_updated=None,
            last_sync_unchanged=None,
            last_sync_removed=None,
            last_sync_failed=None,
            reauthorization_required=False,
        )
    )

    refreshed = {"called": False}

    def _fake_refresh(store_arg, *, settings, oauth_gateway=None):
        refreshed["called"] = True
        return "FRESH-ACCESS"

    monkeypatch.setattr(
        "composition.jira.data_center_hub._refresh_hub_oauth", _fake_refresh
    )

    importer = build_xray_importer(settings, workspace_id=DEFAULT_WORKSPACE_ID)

    assert refreshed["called"] is True
    assert "FRESH-ACCESS" in importer._client.headers["Authorization"]
    assert "EXPIRED-ACCESS" not in importer._client.headers["Authorization"]
