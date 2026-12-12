"""Unit coverage for Jira work-item configuration adapter seams (#410)."""

from __future__ import annotations

import pytest

from application.work_items.errors import ConnectionFailedError, PermissionDeniedError
from application.work_items.models import ProjectRequest, WorkItemCaller
from composition.errors import JiraConnectorError
from composition.jira.work_item_config import (
    JiraWorkspaceAccessAuthorizer,
    _default,
    _users,
)
from domain.auth.models import WorkspaceMembership
from domain.errors import ConnectorAuthError
from infrastructure.connectors.jira.work_item_meta import JiraWorkItemMetaReader
from test.composition.work_item_config_contract.harness import CloudHarness


class _MemMemberships:
    def __init__(self, rows: list[WorkspaceMembership] | None = None) -> None:
        self.rows = {
            (row.principal_id, row.workspace_id): row for row in (rows or [])
        }

    def get_membership(
        self, principal_id: str, workspace_id: str
    ) -> WorkspaceMembership | None:
        return self.rows.get((principal_id, workspace_id))


def test_authorizer_denies_non_member() -> None:
    authorizer = JiraWorkspaceAccessAuthorizer(
        workspace_id="ws_a",
        memberships=_MemMemberships(),
        selected_project_keys=lambda: ("ENG",),
    )
    with pytest.raises(PermissionDeniedError):
        authorizer.authorize_workspace(
            WorkItemCaller(user_id="usr_1", workspace_id="ws_a")
        )


def test_authorizer_allows_active_member() -> None:
    authorizer = JiraWorkspaceAccessAuthorizer(
        workspace_id="ws_a",
        memberships=_MemMemberships(
            [
                WorkspaceMembership(
                    principal_id="usr_1",
                    workspace_id="ws_a",
                    role="member",
                    status="active",
                )
            ]
        ),
        selected_project_keys=lambda: ("ENG",),
    )
    authorizer.authorize_workspace(
        WorkItemCaller(user_id="usr_1", workspace_id="ws_a")
    )


def test_authorizer_allows_active_system_admin_without_membership() -> None:
    """Active System Admin is not blocked by missing workspace membership (#509)."""
    authorizer = JiraWorkspaceAccessAuthorizer(
        workspace_id="ws_a",
        memberships=_MemMemberships(),
        selected_project_keys=lambda: ("ENG",),
        membership_independent=lambda uid: uid == "usr_admin",
    )
    authorizer.authorize_workspace(
        WorkItemCaller(user_id="usr_admin", workspace_id="ws_a")
    )


def test_authorizer_still_enforces_selected_projects_for_admin() -> None:
    authorizer = JiraWorkspaceAccessAuthorizer(
        workspace_id="ws_a",
        memberships=_MemMemberships(),
        selected_project_keys=lambda: ("ENG",),
        membership_independent=lambda uid: uid == "usr_admin",
    )
    with pytest.raises(PermissionDeniedError):
        authorizer.authorize_project(
            WorkItemCaller(user_id="usr_admin", workspace_id="ws_a"),
            "OTHER",
        )


def test_default_preserves_array_of_option_mappings() -> None:
    value = _default(
        [
            {"id": "10", "name": "backend"},
            {"id": "11", "name": "urgent"},
            "junk",
        ]
    )

    assert value is not None
    assert [entry.display_name for entry in value] == ["backend", "urgent"]


def test_assignable_auth_errors_are_permission_denied_not_reauth() -> None:
    class _Rejecting:
        def get_json(self, path, *, params=None):  # noqa: ANN001, ANN201
            raise ConnectorAuthError("missing read:jira-user")

    with pytest.raises(PermissionDeniedError):
        _users(JiraWorkItemMetaReader(_Rejecting(), "cloud"), "ENG", None)


def test_hub_connector_errors_surface_as_connection_failed(
    tmp_path, monkeypatch
) -> None:  # noqa: ANN001
    harness = CloudHarness(tmp_path, monkeypatch)

    def _boom(*_args, **_kwargs):  # noqa: ANN001, ANN202
        raise JiraConnectorError("refresh failed")

    monkeypatch.setattr(
        "composition.jira.work_item_config.require_workspace_jira_edition",
        _boom,
    )

    with pytest.raises(ConnectionFailedError):
        harness.use_case().execute(harness.caller(), ProjectRequest(project="ENG"))
