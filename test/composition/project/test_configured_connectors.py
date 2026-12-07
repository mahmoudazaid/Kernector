"""Associations accept only configured connectors and their scope kinds (#372)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from application.project.associations import AssociateSource, AssociateSourceRequest
from application.project.projects import CreateProject, CreateProjectRequest
from composition.google_drive.connection import DEFAULT_GOOGLE_DRIVE_CONNECTION_ID
from composition.project.connectors import (
    ConfiguredConnectorScopeKinds,
    configured_connectors,
)
from composition.project.container import build_scope_resolvers
from domain.google_drive.oauth import DriveOAuthConnection
from domain.project.models import SourceScope
from infrastructure.config import JiraDataCenterSettings, Settings, load_settings
from composition.github.connection import WorkspaceBoundGitHubConnectionStore
from infrastructure.connectors.github.sql_oauth import SqlGitHubOAuthConnectionStore
from infrastructure.connectors.github.oauth import (
    GitHubOAuthConnection,
)
from infrastructure.connectors.google_drive.project_scope import (
    DRIVE_FILE_SCOPE_KIND,
    DRIVE_FOLDER_SCOPE_KIND,
)
from infrastructure.connectors.google_drive.sql_oauth import SqlDriveOAuthConnectionStore
from infrastructure.connectors.jira.data_center_state import (
    JiraDataCenterState,
    JiraDataCenterStateStore,
)
from composition.jira.cloud import _bound_jira_grant_store
from infrastructure.connectors.jira.oauth import JiraOAuthConnection
from test.application.project.project_fakes import InMemoryProjectStore


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    base = load_settings()
    return replace(
        base,
        document_catalog=replace(
            base.document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id="ws_a",
        ),
        github=replace(base.github, connector_id=None),
        github_oauth=replace(
            base.github_oauth, token_path=tmp_path / "github-oauth-connection.json"
        ),
        google_oauth=replace(
            base.google_oauth,
            token_path=tmp_path / "google-oauth-connection.json",
        ),
        jira_oauth=replace(
            base.jira_oauth, token_path=tmp_path / "jira-oauth-connection.json"
        ),
        jira_data_center=None,
    )


def _drive_oauth(settings: Settings) -> None:
    SqlDriveOAuthConnectionStore(
        settings.google_oauth.token_path.with_suffix(".sqlite")
    ).save(
        DriveOAuthConnection(
            connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
            refresh_token="1//refresh-secret",
            access_token="ya29.access-secret",
            account_email="ada@example.com",
            granted_scopes=frozenset({"https://www.googleapis.com/auth/drive.readonly"}),
        )
    )


def _github_oauth(settings: Settings, connector_id: str | None) -> None:
    WorkspaceBoundGitHubConnectionStore(SqlGitHubOAuthConnectionStore(settings.github_oauth.token_path.with_suffix('.sqlite')), 'ws_a').save(
        GitHubOAuthConnection(
            access_token="token",
            refresh_token=None,
            account_login="octo",
            owner=None,
            repo=None,
            project_owner=None,
            project_number=None,
            last_synced_at=None,
            last_sync_new=None,
            last_sync_updated=None,
            last_sync_unchanged=None,
            last_sync_removed=None,
            last_sync_failed=None,
            reauthorization_required=False,
            connector_id=connector_id,
        )
    )


def _jira_oauth(settings: Settings, connector_id: str) -> None:
    from test.composition.jira.jira_fakes import seed_workspace_edition

    seed_workspace_edition(settings, edition="cloud", workspace_id="ws_a")
    _bound_jira_grant_store(settings, workspace_id="ws_a").save(
        JiraOAuthConnection("token", None, connector_id=connector_id)
    )


def test_nothing_connected_means_no_configured_connectors(
    settings: Settings,
) -> None:
    assert configured_connectors(settings, workspace_id="ws_a") == {}


def test_connector_ids_come_from_env_and_connection_stores(
    settings: Settings,
) -> None:
    with_env = replace(settings, github=replace(settings.github, connector_id="gh-env"))
    _github_oauth(settings, "gh-oauth")
    _jira_oauth(settings, "jira-cloud")

    assert configured_connectors(with_env, workspace_id="ws_a") == {
        "gh-env": "github",
        "gh-oauth": "github",
        "jira-cloud": "jira",
    }


def test_github_grant_without_a_connector_id_is_not_configured(
    settings: Settings,
) -> None:
    _github_oauth(settings, None)

    assert configured_connectors(settings, workspace_id="ws_a") == {}


def test_data_center_edition_uses_hub_credential_not_cloud_grant(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infrastructure.config import CredentialVaultSettings
    from composition.jira.data_center_hub import submit_hub_pat
    from infrastructure.providers.secret_crypto import SecretCrypto
    from test.composition.jira.jira_fakes import FakeDataCenterClient, seed_workspace_edition

    _jira_oauth(settings, "jira-cloud")
    monkeypatch.setattr(
        "infrastructure.connectors.jira.data_center.HttpJiraDataCenterClient",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("tests must inject a fake Data Center client")
        ),
    )
    data_center = replace(
        settings,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32, key_version=1
        ),
        jira_data_center=JiraDataCenterSettings(
            base_url="https://jira.example.com",
            token=None,
            state_path=tmp_path / "jira-dc-connection.json",
        ),
    )
    seed_workspace_edition(
        data_center,
        edition="data_center",
        workspace_id="ws_a",
        base_url="https://jira.example.com",
        url_provenance="hub_admin",
    )
    view = submit_hub_pat(
        data_center,
        workspace_id="ws_a",
        pat="pat-hub-secret",
        crypto=SecretCrypto(master_key=b"\x42" * 32, key_version=1),
        client_factory=FakeDataCenterClient().factory,
    )

    assert configured_connectors(data_center, workspace_id="ws_a") == {
        view.connector_id: "jira"
    }
    assert "jira-cloud" not in configured_connectors(
        data_center, workspace_id="ws_a"
    )


def test_data_center_hub_connector_id_is_configured(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infrastructure.config import CredentialVaultSettings
    from composition.jira.data_center_hub import submit_hub_pat
    from infrastructure.providers.secret_crypto import SecretCrypto
    from test.composition.jira.jira_fakes import FakeDataCenterClient, seed_workspace_edition

    monkeypatch.setattr(
        "infrastructure.connectors.jira.data_center.HttpJiraDataCenterClient",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("tests must inject a fake Data Center client")
        ),
    )
    state_path = tmp_path / "jira-dc-connection.json"
    catalog_path = tmp_path / "catalog.sqlite"
    data_center = replace(
        settings,
        document_catalog=replace(
            settings.document_catalog,
            sql_path=catalog_path,
            workspace_id="ws_a",
        ),
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32,
            key_version=1,
        ),
        jira_data_center=JiraDataCenterSettings(
            base_url="https://jira.example.com",
            token=None,
            state_path=state_path,
        ),
    )
    seed_workspace_edition(
        data_center,
        edition="data_center",
        workspace_id="ws_a",
        base_url="https://jira.example.com",
        url_provenance="hub_admin",
    )
    client = FakeDataCenterClient()
    view = submit_hub_pat(
        data_center,
        workspace_id="ws_a",
        pat="pat-hub-secret",
        crypto=SecretCrypto(master_key=b"\x42" * 32, key_version=1),
        client_factory=client.factory,
    )

    assert view.connector_id
    assert configured_connectors(data_center, workspace_id="ws_a") == {
        view.connector_id: "jira"
    }


def test_hub_connector_uses_workspace_url_even_when_env_diverges(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#569: configured_connectors uses Hub vault for the workspace URL."""
    from infrastructure.config import CredentialVaultSettings
    from composition.jira.data_center_hub import submit_hub_pat
    from infrastructure.providers.secret_crypto import SecretCrypto
    from test.composition.jira.jira_fakes import FakeDataCenterClient, seed_workspace_edition

    monkeypatch.setattr(
        "infrastructure.connectors.jira.data_center.HttpJiraDataCenterClient",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("tests must inject a fake Data Center client")
        ),
    )
    state_path = tmp_path / "jira-dc-connection.json"
    catalog_path = tmp_path / "catalog.sqlite"
    data_center = replace(
        settings,
        document_catalog=replace(
            settings.document_catalog,
            sql_path=catalog_path,
            workspace_id="ws_a",
        ),
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32,
            key_version=1,
        ),
        jira_data_center=JiraDataCenterSettings(
            base_url="https://jira-env.example.com",
            token=None,
            state_path=state_path,
        ),
    )
    seed_workspace_edition(
        data_center,
        edition="data_center",
        workspace_id="ws_a",
        base_url="https://jira-workspace.example.com",
        url_provenance="hub_admin",
    )
    client = FakeDataCenterClient()
    view = submit_hub_pat(
        data_center,
        workspace_id="ws_a",
        pat="pat-hub-secret",
        crypto=SecretCrypto(master_key=b"\x42" * 32, key_version=1),
        client_factory=client.factory,
    )
    assert view.connector_id
    assert configured_connectors(data_center, workspace_id="ws_a") == {
        view.connector_id: "jira"
    }


def test_scope_kinds_are_keyed_by_the_connector_type(settings: Settings) -> None:
    _github_oauth(settings, "gh-1")
    _jira_oauth(settings, "jira-1")
    _drive_oauth(settings)
    connectors = ConfiguredConnectorScopeKinds(settings, build_scope_resolvers(), workspace_id="ws_a")

    assert connectors.scope_kinds_for("gh-1") == frozenset({"repo"})
    assert connectors.scope_kinds_for("jira-1") == frozenset({"project_key"})
    assert connectors.scope_kinds_for(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID) == frozenset(
        {DRIVE_FOLDER_SCOPE_KIND, DRIVE_FILE_SCOPE_KIND}
    )
    assert connectors.scope_kinds_for("no-such-connector") is None


def test_connected_drive_grant_is_a_configured_connector(settings: Settings) -> None:
    assert configured_connectors(settings, workspace_id="ws_a") == {}
    _drive_oauth(settings)

    assert configured_connectors(settings, workspace_id="ws_a") == {
        DEFAULT_GOOGLE_DRIVE_CONNECTION_ID: "google_drive"
    }


def test_associate_source_accepts_drive_scopes_when_connected(
    settings: Settings,
) -> None:
    _drive_oauth(settings)
    store = InMemoryProjectStore()
    project = CreateProject(store=store).execute(
        CreateProjectRequest(name="Drive Proj", slug="drive-proj")
    )
    connectors = ConfiguredConnectorScopeKinds(settings, build_scope_resolvers(), workspace_id="ws_a")
    associate = AssociateSource(store=store, connectors=connectors)
    folder_scope = SourceScope(
        DEFAULT_GOOGLE_DRIVE_CONNECTION_ID, DRIVE_FOLDER_SCOPE_KIND, "folder-7"
    )
    file_scope = SourceScope(
        DEFAULT_GOOGLE_DRIVE_CONNECTION_ID, DRIVE_FILE_SCOPE_KIND, "file-1"
    )

    folder = associate.execute(
        AssociateSourceRequest(project.project_id, folder_scope, (), "operator")
    )
    file_assoc = associate.execute(
        AssociateSourceRequest(project.project_id, file_scope, (), "operator")
    )

    assert folder.scope == folder_scope
    assert file_assoc.scope == file_scope
