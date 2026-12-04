"""Hub connector permission matrix (#567 / #496 Story A seam 2)."""

from __future__ import annotations

from composition.auth.connector_permission import (
    may_manage_workspace_connectors,
    may_read_safe_workspace_jira_status,
)
from domain.auth.authorization import CatalogAuthorizationPolicy, RoleAssignments
from domain.auth.permissions import DEFAULT_PERMISSION_SCHEME
from domain.jira.workspace_config import (
    WorkspaceJiraConfig,
    safe_workspace_jira_config_view,
)


def _ws_a(role: str) -> RoleAssignments:
    return RoleAssignments(
        workspace_roles={"ws_a": role},
        workspace_schemes={"ws_a": DEFAULT_PERMISSION_SCHEME},
    )


def test_member_cannot_manage_workspace_connectors() -> None:
    assert (
        may_manage_workspace_connectors(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=_ws_a("member"),
            workspace_id="ws_a",
        )
        is False
    )


def test_viewer_cannot_manage_workspace_connectors() -> None:
    assert (
        may_manage_workspace_connectors(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=_ws_a("viewer"),
            workspace_id="ws_a",
        )
        is False
    )


def test_workspace_admin_may_manage_workspace_connectors() -> None:
    assert (
        may_manage_workspace_connectors(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=_ws_a("workspace_admin"),
            workspace_id="ws_a",
        )
        is True
    )


def test_system_admin_may_manage_workspace_connectors() -> None:
    assert (
        may_manage_workspace_connectors(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(system_roles=("system_admin",)),
            workspace_id="ws_a",
        )
        is True
    )


def test_cross_workspace_admin_cannot_manage_other_workspace_connectors() -> None:
    assert (
        may_manage_workspace_connectors(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(
                workspace_roles={"ws_other": "workspace_admin"},
                workspace_schemes={"ws_other": DEFAULT_PERMISSION_SCHEME},
            ),
            workspace_id="ws_a",
        )
        is False
    )


def test_member_and_viewer_may_read_safe_jira_status() -> None:
    policy = CatalogAuthorizationPolicy()
    for role in ("member", "viewer", "workspace_admin"):
        assert (
            may_read_safe_workspace_jira_status(
                authz_policy=policy,
                assignments=_ws_a(role),
                workspace_id="ws_a",
            )
            is True
        )


def test_outsider_cannot_read_safe_jira_status() -> None:
    assert (
        may_read_safe_workspace_jira_status(
            authz_policy=CatalogAuthorizationPolicy(),
            assignments=RoleAssignments(
                workspace_roles={"ws_other": "member"},
                workspace_schemes={"ws_other": DEFAULT_PERMISSION_SCHEME},
            ),
            workspace_id="ws_a",
        )
        is False
    )


def test_put_and_mutations_require_connectors_manage_not_read() -> None:
    """GET/status is open to members; PUT/mutations need connectors.manage."""
    policy = CatalogAuthorizationPolicy()
    member = _ws_a("member")
    assert may_read_safe_workspace_jira_status(
        authz_policy=policy, assignments=member, workspace_id="ws_a"
    )
    assert not may_manage_workspace_connectors(
        authz_policy=policy, assignments=member, workspace_id="ws_a"
    )


def test_non_admin_safe_view_omits_url_provenance() -> None:
    config = WorkspaceJiraConfig(
        workspace_id="ws_a",
        edition="data_center",
        base_url="http://jira.internal.example",
        url_provenance="legacy_http_grandfathered",
        version=2,
    )
    view = safe_workspace_jira_config_view(config, include_sensitive=False)
    assert view.edition == "data_center"
    assert view.base_url == "http://jira.internal.example"
    assert view.version == 2
    assert view.url_provenance is None
    assert view.http_grandfather_warning is True


def test_admin_view_includes_url_provenance() -> None:
    config = WorkspaceJiraConfig(
        workspace_id="ws_a",
        edition="data_center",
        base_url="https://jira.example.com",
        url_provenance="hub_admin",
        version=1,
    )
    view = safe_workspace_jira_config_view(config, include_sensitive=True)
    assert view.url_provenance == "hub_admin"
    assert view.http_grandfather_warning is False
