"""Pure workspace list visibility and available_actions policy (#457)."""

from __future__ import annotations

from dataclasses import dataclass

from domain.auth.models import WorkspaceMembership, WorkspaceRecord

ENTER_WORKSPACE = "enter_workspace"


@dataclass(frozen=True, slots=True)
class WorkspaceListRow:
    """One workspace row for the list API / UI (#457)."""

    workspace_id: str
    name: str
    lifecycle: str
    role: str | None
    available_actions: tuple[str, ...]


def build_workspace_list(
    *,
    workspaces: tuple[WorkspaceRecord, ...],
    memberships: tuple[WorkspaceMembership, ...],
    system_wide: bool,
) -> tuple[WorkspaceListRow, ...]:
    """Build ordered list rows from registry + caller's memberships.

    System-wide callers see every registry row (including archived). Membership
    callers see only non-archived registry rows with an active membership.
    ``enter_workspace`` requires active membership and active lifecycle; it
    does not consult project readability.
    """
    active_by_ws = {
        row.workspace_id: row
        for row in memberships
        if row.status == "active"
    }
    by_id = {row.workspace_id: row for row in workspaces}

    if system_wide:
        selected = tuple(workspaces)
    else:
        selected = tuple(
            by_id[workspace_id]
            for workspace_id in active_by_ws
            if workspace_id in by_id and by_id[workspace_id].lifecycle != "archived"
        )

    rows: list[WorkspaceListRow] = []
    for record in selected:
        membership = active_by_ws.get(record.workspace_id)
        role = None if membership is None else membership.role
        actions: tuple[str, ...] = ()
        if membership is not None and record.lifecycle == "active":
            actions = (ENTER_WORKSPACE,)
        rows.append(
            WorkspaceListRow(
                workspace_id=record.workspace_id,
                name=record.name,
                lifecycle=record.lifecycle,
                role=role,
                available_actions=actions,
            )
        )
    return tuple(rows)
