"""Workspace Hub Jira configuration use cases (#567 seam 4)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from application.errors import (
    InputRejectedError,
    JiraDisconnectRequiredError,
    JiraStaleConfigurationVersionError,
)
from application.jira.workspace_config import (
    GetWorkspaceJiraConfig,
    PutWorkspaceJiraConfig,
    PutWorkspaceJiraConfigRequest,
)
from domain.jira.workspace_config import WorkspaceJiraConfig
from infrastructure.connectors.jira.sql_workspace_config import (
    SqlWorkspaceJiraConfigStore,
)


@dataclass
class FakeConnectionProbe:
    cloud_workspaces: set[str] = field(default_factory=set)
    dc_workspaces: set[str] = field(default_factory=set)

    def has_cloud_grant(self, workspace_id: str) -> bool:
        return workspace_id in self.cloud_workspaces

    def has_dc_credential(self, workspace_id: str) -> bool:
        return workspace_id in self.dc_workspaces


def _put(
    store: SqlWorkspaceJiraConfigStore,
    probe: FakeConnectionProbe | None = None,
) -> PutWorkspaceJiraConfig:
    return PutWorkspaceJiraConfig(
        config_store=store,
        connection_probe=probe or FakeConnectionProbe(),
    )


def _get(store: SqlWorkspaceJiraConfigStore) -> GetWorkspaceJiraConfig:
    return GetWorkspaceJiraConfig(config_store=store)


def test_get_absent_returns_null_edition_and_version_zero(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    view = _get(store).execute("ws_a", include_sensitive=False)

    assert view.workspace_id == "ws_a"
    assert view.edition is None
    assert view.base_url is None
    assert view.version == 0
    assert view.url_provenance is None
    assert view.http_grandfather_warning is False


def test_get_does_not_write_absent_row(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    _get(store).execute("ws_a", include_sensitive=False)

    assert store.get("ws_a") is None


def test_put_creates_cloud_at_expected_version_zero(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    view = _put(store).execute(
        PutWorkspaceJiraConfigRequest(
            workspace_id="ws_a",
            edition="cloud",
            base_url=None,
            expected_version=0,
        ),
        include_sensitive=True,
    )

    assert view.edition == "cloud"
    assert view.base_url is None
    assert view.version == 1
    assert store.get("ws_a") is not None


def test_put_creates_data_center_with_https_hub_admin(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    view = _put(store).execute(
        PutWorkspaceJiraConfigRequest(
            workspace_id="ws_a",
            edition="data_center",
            base_url="https://jira.example.com/",
            expected_version=0,
        ),
        include_sensitive=True,
    )

    assert view.edition == "data_center"
    assert view.base_url == "https://jira.example.com"
    assert view.version == 1
    assert view.url_provenance == "hub_admin"


def test_put_rejects_http_base_url_until_story_d(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    with pytest.raises(InputRejectedError, match="https"):
        _put(store).execute(
            PutWorkspaceJiraConfigRequest(
                workspace_id="ws_a",
                edition="data_center",
                base_url="http://jira.example.com",
                expected_version=0,
            ),
            include_sensitive=True,
        )


def test_put_cas_conflict_raises_stale_configuration_version(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    put = _put(store)
    put.execute(
        PutWorkspaceJiraConfigRequest(
            workspace_id="ws_a",
            edition="cloud",
            base_url=None,
            expected_version=0,
        ),
        include_sensitive=False,
    )

    with pytest.raises(JiraStaleConfigurationVersionError):
        put.execute(
            PutWorkspaceJiraConfigRequest(
                workspace_id="ws_a",
                edition="cloud",
                base_url=None,
                expected_version=99,
            ),
            include_sensitive=False,
        )


def test_put_increments_version_on_success(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    put = _put(store)
    first = put.execute(
        PutWorkspaceJiraConfigRequest(
            workspace_id="ws_a",
            edition="cloud",
            base_url=None,
            expected_version=0,
        ),
        include_sensitive=False,
    )
    assert first.version == 1
    view = put.execute(
        PutWorkspaceJiraConfigRequest(
            workspace_id="ws_a",
            edition="data_center",
            base_url="https://jira.example.com",
            expected_version=1,
        ),
        include_sensitive=False,
    )

    assert view.edition == "data_center"
    assert view.version == 2


def test_put_rejects_stale_create_after_first_write(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    put = _put(store)
    put.execute(
        PutWorkspaceJiraConfigRequest(
            workspace_id="ws_a",
            edition="cloud",
            base_url=None,
            expected_version=0,
        ),
        include_sensitive=False,
    )
    with pytest.raises(JiraStaleConfigurationVersionError):
        put.execute(
            PutWorkspaceJiraConfigRequest(
                workspace_id="ws_a",
                edition="data_center",
                base_url="https://jira-b.example.com",
                expected_version=0,
            ),
            include_sensitive=False,
        )
    assert store.get("ws_a") is not None
    assert store.get("ws_a").edition == "cloud"


def test_disconnect_required_blocks_cloud_to_dc_with_cloud_grant(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.save(
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="cloud",
            base_url=None,
            url_provenance=None,
            version=0,
        ),
        expected_version=0,
    )
    probe = FakeConnectionProbe(cloud_workspaces={"ws_a"})

    with pytest.raises(JiraDisconnectRequiredError):
        _put(store, probe).execute(
            PutWorkspaceJiraConfigRequest(
                workspace_id="ws_a",
                edition="data_center",
                base_url="https://jira.example.com",
                expected_version=1,
            ),
            include_sensitive=False,
        )


def test_disconnect_required_blocks_dc_to_cloud_with_dc_credential(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.save(
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="https://jira.example.com",
            url_provenance="hub_admin",
            version=0,
        ),
        expected_version=0,
    )
    probe = FakeConnectionProbe(dc_workspaces={"ws_a"})

    with pytest.raises(JiraDisconnectRequiredError):
        _put(store, probe).execute(
            PutWorkspaceJiraConfigRequest(
                workspace_id="ws_a",
                edition="cloud",
                base_url=None,
                expected_version=1,
            ),
            include_sensitive=False,
        )


def test_disconnect_required_blocks_dc_url_change_with_dc_credential(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.save(
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="https://jira.example.com",
            url_provenance="hub_admin",
            version=0,
        ),
        expected_version=0,
    )
    probe = FakeConnectionProbe(dc_workspaces={"ws_a"})

    with pytest.raises(JiraDisconnectRequiredError):
        _put(store, probe).execute(
            PutWorkspaceJiraConfigRequest(
                workspace_id="ws_a",
                edition="data_center",
                base_url="https://other.example.com",
                expected_version=1,
            ),
            include_sensitive=False,
        )


def test_put_allows_same_edition_when_connected(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.save(
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="cloud",
            base_url=None,
            url_provenance=None,
            version=0,
        ),
        expected_version=0,
    )
    probe = FakeConnectionProbe(cloud_workspaces={"ws_a"})

    view = _put(store, probe).execute(
        PutWorkspaceJiraConfigRequest(
            workspace_id="ws_a",
            edition="cloud",
            base_url=None,
            expected_version=1,
        ),
        include_sensitive=False,
    )

    assert view.edition == "cloud"
    assert view.version == 2


def test_dc_probe_errors_propagate_and_block_put(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.save(
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="https://jira.example.com",
            url_provenance="hub_admin",
            version=0,
        ),
        expected_version=0,
    )

    class BoomProbe:
        def has_cloud_grant(self, workspace_id: str) -> bool:
            return False

        def has_dc_credential(self, workspace_id: str) -> bool:
            raise RuntimeError("vault broken")

    with pytest.raises(RuntimeError, match="vault broken"):
        _put(store, BoomProbe()).execute(  # type: ignore[arg-type]
            PutWorkspaceJiraConfigRequest(
                workspace_id="ws_a",
                edition="cloud",
                base_url=None,
                expected_version=1,
            ),
            include_sensitive=False,
        )


def test_get_surfaces_grandfather_warning_without_credentials(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.save(
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="http://jira.internal.example",
            url_provenance="legacy_http_grandfathered",
            version=0,
        ),
        expected_version=0,
    )
    view = _get(store).execute("ws_a", include_sensitive=False)

    assert view.http_grandfather_warning is True
    assert view.url_provenance is None
    assert view.base_url == "http://jira.internal.example"


def test_put_keeps_grandfathered_http_url_unchanged(tmp_path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    seeded = store.save(
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="http://jira.internal.example:8080/jira",
            url_provenance="legacy_http_grandfathered",
            version=0,
        ),
        expected_version=0,
    )

    view = _put(store).execute(
        PutWorkspaceJiraConfigRequest(
            workspace_id="ws_a",
            edition="data_center",
            base_url="http://jira.internal.example:8080/jira",
            expected_version=seeded.version,
        ),
        include_sensitive=True,
    )

    assert view.edition == "data_center"
    assert view.base_url == "http://jira.internal.example:8080/jira"
    assert view.url_provenance == "legacy_http_grandfathered"
    assert view.http_grandfather_warning is True
    assert view.version == seeded.version + 1
    stored = store.get("ws_a")
    assert stored is not None
    assert stored.url_provenance == "legacy_http_grandfathered"


def test_put_rejects_changed_http_url_even_when_row_was_grandfathered(
    tmp_path,
) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    seeded = store.save(
        WorkspaceJiraConfig(
            workspace_id="ws_a",
            edition="data_center",
            base_url="http://jira.internal.example",
            url_provenance="legacy_http_grandfathered",
            version=0,
        ),
        expected_version=0,
    )

    with pytest.raises(InputRejectedError, match="https"):
        _put(store).execute(
            PutWorkspaceJiraConfigRequest(
                workspace_id="ws_a",
                edition="data_center",
                base_url="http://jira.other.example",
                expected_version=seeded.version,
            ),
            include_sensitive=True,
        )
