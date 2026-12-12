"""#457 Seam 3: list_workspaces application use case."""

from __future__ import annotations

from dataclasses import dataclass, field

from application.auth.list_workspaces import (
    WorkspaceListResult,
    list_workspaces_for_caller,
)
from domain.auth.models import WorkspaceMembership, WorkspaceRecord
from domain.auth.workspace_listing import ENTER_WORKSPACE, WorkspaceListRow


@dataclass
class FakeRegistry:
    rows: dict[str, WorkspaceRecord] = field(default_factory=dict)

    def list_workspaces(self) -> tuple[WorkspaceRecord, ...]:
        return tuple(
            sorted(self.rows.values(), key=lambda r: r.workspace_id)
        )

    def get_workspace(self, workspace_id: str) -> WorkspaceRecord | None:
        return self.rows.get(workspace_id)


@dataclass
class FakeMemberships:
    rows: list[WorkspaceMembership] = field(default_factory=list)

    def list_memberships(self, principal_id: str) -> tuple[WorkspaceMembership, ...]:
        return tuple(m for m in self.rows if m.principal_id == principal_id)


def test_system_wide_caller_sees_archived_without_enter() -> None:
    registry = FakeRegistry(
        rows={
            "ws_a": WorkspaceRecord("ws_a", "ws_a", "active"),
            "ws_z": WorkspaceRecord("ws_z", "Old", "archived"),
        }
    )
    result = list_workspaces_for_caller(
        registry=registry,
        memberships=FakeMemberships(),
        principal_id="usr_admin",
        system_wide=True,
    )
    assert result == WorkspaceListResult(
        available_actions=(),
        workspaces=(
            WorkspaceListRow("ws_a", "ws_a", "active", None, ()),
            WorkspaceListRow("ws_z", "Old", "archived", None, ()),
        ),
    )


def test_membership_independent_enter_grants_enter_on_active_only() -> None:
    registry = FakeRegistry(
        rows={
            "ws_a": WorkspaceRecord("ws_a", "ws_a", "active"),
            "ws_z": WorkspaceRecord("ws_z", "Old", "archived"),
        }
    )
    result = list_workspaces_for_caller(
        registry=registry,
        memberships=FakeMemberships(),
        principal_id="usr_admin",
        system_wide=True,
        membership_independent_enter=True,
    )
    assert result.workspaces == (
        WorkspaceListRow("ws_a", "ws_a", "active", None, (ENTER_WORKSPACE,)),
        WorkspaceListRow("ws_z", "Old", "archived", None, ()),
    )


def test_member_sees_only_active_membership_rows_with_enter() -> None:
    registry = FakeRegistry(
        rows={
            "ws_a": WorkspaceRecord("ws_a", "Acme", "active"),
            "ws_b": WorkspaceRecord("ws_b", "ws_b", "active"),
        }
    )
    memberships = FakeMemberships(
        rows=[
            WorkspaceMembership("usr_m", "ws_a", "member", "active"),
        ]
    )
    result = list_workspaces_for_caller(
        registry=registry,
        memberships=memberships,
        principal_id="usr_m",
        system_wide=False,
    )
    assert result.available_actions == ()
    assert result.workspaces == (
        WorkspaceListRow("ws_a", "Acme", "active", "member", (ENTER_WORKSPACE,)),
    )


def test_empty_registry_returns_empty_lists() -> None:
    result = list_workspaces_for_caller(
        registry=FakeRegistry(),
        memberships=FakeMemberships(),
        principal_id="usr_x",
        system_wide=True,
    )
    assert result == WorkspaceListResult(available_actions=(), workspaces=())


def test_can_create_adds_page_action_and_owned_visibility() -> None:
    registry = FakeRegistry(
        rows={
            "ws_owned": WorkspaceRecord(
                "ws_owned", "Owned", "active", created_by_user_id="usr_c"
            ),
            "ws_other": WorkspaceRecord(
                "ws_other", "Other", "active", created_by_user_id="usr_z"
            ),
        }
    )
    result = list_workspaces_for_caller(
        registry=registry,
        memberships=FakeMemberships(),
        principal_id="usr_c",
        system_wide=False,
        can_create=True,
    )
    assert result.available_actions == ("create_workspace",)
    assert result.workspaces == (
        WorkspaceListRow("ws_owned", "Owned", "active", None, ()),
    )


def test_without_can_create_page_action_absent_and_owned_hidden() -> None:
    registry = FakeRegistry(
        rows={
            "ws_owned": WorkspaceRecord(
                "ws_owned", "Owned", "active", created_by_user_id="usr_c"
            ),
        }
    )
    result = list_workspaces_for_caller(
        registry=registry,
        memberships=FakeMemberships(),
        principal_id="usr_c",
        system_wide=False,
        can_create=False,
    )
    assert result.available_actions == ()
    assert result.workspaces == ()
