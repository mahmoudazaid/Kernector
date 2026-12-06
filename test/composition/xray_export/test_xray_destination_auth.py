"""Seam 2: authorize Xray destination by site/instance + project intersection (#569)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from application.errors import XrayUnauthorizedDestinationError
from composition.xray_export.destination import (
    authorize_xray_destination,
)
from infrastructure.config import XraySettings, load_settings
from infrastructure.connectors.jira.data_center import configured_instance_id
from test.composition.jira.jira_fakes import (
    ACME,
    BETA,
    DEFAULT_WORKSPACE_ID,
    connection,
    dc_settings,
    jira_settings,
    stores,
)


def _xray(**overrides: object) -> XraySettings:
    values: dict[str, object] = {
        "deployment": "cloud",
        "project_key": "QA",
        "link_type": "Test",
        "client_id": "xray-client-id",
        "client_secret": "xray-client-secret",
    }
    values.update(overrides)
    return XraySettings(**values)  # type: ignore[arg-type]


def test_cloud_authorizes_intersection_of_selection_and_caller_scope(
    tmp_path: Path,
) -> None:
    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray())
    _, grants = stores(settings)
    grants.save(connection(site=ACME, project_keys=("QA", "ENG")))

    dest = authorize_xray_destination(
        settings,
        workspace_id=DEFAULT_WORKSPACE_ID,
        project_key="QA",
        caller_project_keys=frozenset({"QA", "OPS"}),
    )

    assert dest.site_id == ACME.cloud_id
    assert dest.site_url == ACME.site_url
    assert dest.project_key == "QA"


def test_same_project_key_on_other_site_is_not_the_resolved_destination(
    tmp_path: Path,
) -> None:
    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray())
    _, grants = stores(settings)
    grants.save(connection(site=ACME, project_keys=("QA",)))

    dest = authorize_xray_destination(
        settings,
        workspace_id=DEFAULT_WORKSPACE_ID,
        project_key="QA",
        caller_project_keys=frozenset({"QA"}),
    )

    assert dest.site_id == ACME.cloud_id
    assert dest.site_id != BETA.cloud_id


def test_selected_project_outside_caller_scope_rejected(tmp_path: Path) -> None:
    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray())
    _, grants = stores(settings)
    grants.save(connection(site=ACME, project_keys=("QA",)))

    with pytest.raises(XrayUnauthorizedDestinationError):
        authorize_xray_destination(
            settings,
            workspace_id=DEFAULT_WORKSPACE_ID,
            project_key="QA",
            caller_project_keys=frozenset({"ENG"}),
        )


def test_caller_project_outside_connection_selection_rejected(
    tmp_path: Path,
) -> None:
    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray())
    _, grants = stores(settings)
    grants.save(connection(site=ACME, project_keys=("ENG",)))

    with pytest.raises(XrayUnauthorizedDestinationError):
        authorize_xray_destination(
            settings,
            workspace_id=DEFAULT_WORKSPACE_ID,
            project_key="QA",
            caller_project_keys=frozenset({"QA"}),
        )


def test_empty_connection_selection_rejected(tmp_path: Path) -> None:
    settings = replace(jira_settings(load_settings(), tmp_path), xray=_xray())
    _, grants = stores(settings)
    grants.save(connection(site=ACME, project_keys=()))

    with pytest.raises(XrayUnauthorizedDestinationError):
        authorize_xray_destination(
            settings,
            workspace_id=DEFAULT_WORKSPACE_ID,
            project_key="QA",
            caller_project_keys=frozenset({"QA"}),
        )


def test_data_center_uses_instance_id_and_hub_project_keys(tmp_path: Path) -> None:
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterCredentialStore,
    )
    from infrastructure.providers.secret_crypto import SecretCrypto
    from domain.jira.data_center_credentials import JiraDataCenterCredential

    settings = dc_settings(load_settings(), tmp_path, token="hub-pat")
    settings = replace(settings, xray=_xray(project_key="ENG"))
    path = settings.document_catalog.sql_path
    assert path is not None
    vault = settings.credential_vault
    store = SqlJiraDataCenterCredentialStore(
        path,
        crypto=SecretCrypto(
            master_key=vault.master_key, key_version=vault.key_version
        ),
    )
    current = store.load(DEFAULT_WORKSPACE_ID)
    assert current is not None
    secrets = store.reveal(DEFAULT_WORKSPACE_ID)
    assert secrets is not None
    store.save(
        DEFAULT_WORKSPACE_ID,
        JiraDataCenterCredential(
            credential_type=current.credential_type,
            configured_instance_id=current.configured_instance_id,
            connector_id=current.connector_id,
            access_token=secrets.access_token,
            refresh_token=secrets.refresh_token,
            pat=secrets.pat,
            access_token_expires_at=current.access_token_expires_at,
            account_name=current.account_name,
            site=current.site,
            project_keys=("ENG",),
            last_synced_at=None,
            last_sync_new=None,
            last_sync_updated=None,
            last_sync_unchanged=None,
            last_sync_removed=None,
            last_sync_failed=None,
            reauthorization_required=False,
        ),
    )

    dest = authorize_xray_destination(
        settings,
        workspace_id=DEFAULT_WORKSPACE_ID,
        project_key="ENG",
        caller_project_keys=frozenset({"ENG"}),
    )

    assert dest.site_id == configured_instance_id("https://jira.example.com/jira")
    assert dest.project_key == "ENG"
