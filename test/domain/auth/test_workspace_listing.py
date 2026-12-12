"""#457 Seam 1: workspace list visibility and available_actions policy."""

from __future__ import annotations

from domain.auth.models import WorkspaceMembership, WorkspaceRecord
from domain.auth.workspace_listing import (
    ENTER_WORKSPACE,
    WorkspaceListRow,
    build_workspace_list,
)


def _ws(
    workspace_id: str,
    *,
    name: str | None = None,
    lifecycle: str = "active",
    created_by_user_id: str | None = None,
) -> WorkspaceRecord:
    return WorkspaceRecord(
        workspace_id=workspace_id,
        name=name or workspace_id,
        lifecycle=lifecycle,  # type: ignore[arg-type]
        created_by_user_id=created_by_user_id,
    )


def _membership(
    workspace_id: str,
    *,
    role: str = "member",
    status: str = "active",
) -> WorkspaceMembership:
    return WorkspaceMembership(
        principal_id="usr_a",
        workspace_id=workspace_id,
        role=role,
        status=status,  # type: ignore[arg-type]
    )


def test_system_wide_lists_all_including_archived_without_enter_on_archived() -> None:
    rows = build_workspace_list(
        workspaces=(
            _ws("ws_a"),
            _ws("ws_archived", lifecycle="archived"),
        ),
        memberships=(),
        system_wide=True,
    )
    by_id = {row.workspace_id: row for row in rows}
    assert by_id["ws_a"] == WorkspaceListRow(
        workspace_id="ws_a",
        name="ws_a",
        lifecycle="active",
        role=None,
        available_actions=(),
    )
    assert by_id["ws_archived"].lifecycle == "archived"
    assert ENTER_WORKSPACE not in by_id["ws_archived"].available_actions
    assert by_id["ws_archived"].role is None


def test_membership_scoped_lists_active_membership_non_archived_with_enter() -> None:
    rows = build_workspace_list(
        workspaces=(
            _ws("ws_a", name="Acme"),
            _ws("ws_b"),
            _ws("ws_archived", lifecycle="archived"),
        ),
        memberships=(
            _membership("ws_a", role="workspace_admin"),
            _membership("ws_archived", role="member"),
            _membership("ws_gone", role="member"),  # no registry row
        ),
        system_wide=False,
    )
    assert rows == (
        WorkspaceListRow(
            workspace_id="ws_a",
            name="Acme",
            lifecycle="active",
            role="workspace_admin",
            available_actions=(ENTER_WORKSPACE,),
        ),
    )


def test_active_member_gets_enter_even_without_readable_projects_signal() -> None:
    """Readable projects are not an input; membership + active lifecycle suffice."""
    rows = build_workspace_list(
        workspaces=(_ws("ws_empty"),),
        memberships=(_membership("ws_empty", role="viewer"),),
        system_wide=False,
    )
    assert rows[0].available_actions == (ENTER_WORKSPACE,)
    assert rows[0].role == "viewer"


def test_system_wide_with_membership_includes_role_and_enter_on_active() -> None:
    rows = build_workspace_list(
        workspaces=(_ws("ws_a"), _ws("ws_b")),
        memberships=(_membership("ws_a", role="member"),),
        system_wide=True,
    )
    by_id = {row.workspace_id: row for row in rows}
    assert by_id["ws_a"].role == "member"
    assert by_id["ws_a"].available_actions == (ENTER_WORKSPACE,)
    assert by_id["ws_b"].role is None
    assert by_id["ws_b"].available_actions == ()


def test_membership_independent_enter_allows_active_without_membership() -> None:
    """#509: only System Admin enter flag grants enter without membership."""
    rows = build_workspace_list(
        workspaces=(
            _ws("ws_a"),
            _ws("ws_archived", lifecycle="archived"),
        ),
        memberships=(),
        system_wide=True,
        membership_independent_enter=True,
    )
    by_id = {row.workspace_id: row for row in rows}
    assert by_id["ws_a"].role is None
    assert by_id["ws_a"].available_actions == (ENTER_WORKSPACE,)
    assert by_id["ws_archived"].role is None
    assert ENTER_WORKSPACE not in by_id["ws_archived"].available_actions


def test_system_wide_manage_alone_does_not_grant_membership_independent_enter() -> None:
    """Delegated ``system.workspaces.manage`` lists all but cannot enter alone."""
    rows = build_workspace_list(
        workspaces=(_ws("ws_a"),),
        memberships=(),
        system_wide=True,
        membership_independent_enter=False,
    )
    assert rows[0].role is None
    assert rows[0].available_actions == ()


def test_disabled_membership_does_not_grant_enter_or_membership_visibility() -> None:
    rows = build_workspace_list(
        workspaces=(_ws("ws_a"),),
        memberships=(_membership("ws_a", status="disabled"),),
        system_wide=False,
    )
    assert rows == ()


def test_create_only_sees_owned_active_rows_without_enter() -> None:
    """Creator-only visibility uses created_by_user_id; no membership → no enter."""
    rows = build_workspace_list(
        workspaces=(
            _ws("ws_mine", name="Mine", created_by_user_id="usr_a"),
            _ws("ws_other", created_by_user_id="usr_b"),
            _ws("ws_legacy"),  # nullable created_by → not creator-visible
            _ws("ws_archived", lifecycle="archived", created_by_user_id="usr_a"),
        ),
        memberships=(),
        system_wide=False,
        caller_user_id="usr_a",
        can_create=True,
    )
    assert rows == (
        WorkspaceListRow(
            workspace_id="ws_mine",
            name="Mine",
            lifecycle="active",
            role=None,
            available_actions=(),
        ),
    )


def test_revoking_create_removes_creator_only_visibility() -> None:
    """Without can_create, owned rows are hidden unless membership/manage applies."""
    rows = build_workspace_list(
        workspaces=(_ws("ws_mine", created_by_user_id="usr_a"),),
        memberships=(),
        system_wide=False,
        caller_user_id="usr_a",
        can_create=False,
    )
    assert rows == ()


def test_create_plus_membership_unions_owned_and_assigned() -> None:
    rows = build_workspace_list(
        workspaces=(
            _ws("ws_owned", created_by_user_id="usr_a"),
            _ws("ws_member", name="Joined"),
        ),
        memberships=(_membership("ws_member", role="viewer"),),
        system_wide=False,
        caller_user_id="usr_a",
        can_create=True,
    )
    by_id = {row.workspace_id: row for row in rows}
    assert set(by_id) == {"ws_owned", "ws_member"}
    assert by_id["ws_owned"].available_actions == ()
    assert by_id["ws_member"].available_actions == (ENTER_WORKSPACE,)
    assert by_id["ws_member"].role == "viewer"
