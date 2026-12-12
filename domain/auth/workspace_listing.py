"""Pure workspace list visibility and available_actions policy (#457, #583)."""

from __future__ import annotations

from dataclasses import dataclass

from domain.auth.models import WorkspaceMembership, WorkspaceRecord

ENTER_WORKSPACE = "enter_workspace"
CREATE_WORKSPACE = "create_workspace"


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
    caller_user_id: str = "",
    can_create: bool = False,
    membership_independent_enter: bool = False,
) -> tuple[WorkspaceListRow, ...]:
    """Build ordered list rows from registry + caller's memberships.

    System-wide callers (``system.workspaces.manage``) see every registry row
    (including archived). Membership callers see non-archived registry rows
    with an active membership. Callers with ``system.workspaces.create`` also
    see non-archived rows they created (``created_by_user_id == caller``);
    revoking create removes that visibility immediately. Legacy rows with
    nullable ``created_by_user_id`` are not creator-visible.

    ``enter_workspace`` requires an active lifecycle and either active
    membership or ``membership_independent_enter`` (active System Admin only;
    #509). It does not consult project readability. ``system_wide`` alone
    never grants enter.
    """
    active_by_ws = {
        row.workspace_id: row
        for row in memberships
        if row.status == "active"
    }

    if system_wide:
        selected = tuple(workspaces)
    else:
        visible_ids = set(active_by_ws)
        if can_create and caller_user_id:
            visible_ids.update(
                record.workspace_id
                for record in workspaces
                if record.created_by_user_id == caller_user_id
            )
        # Preserve registry order for stable list responses.
        selected = tuple(
            record
            for record in workspaces
            if record.workspace_id in visible_ids and record.lifecycle != "archived"
        )

    rows: list[WorkspaceListRow] = []
    for record in selected:
        membership = active_by_ws.get(record.workspace_id)
        role = None if membership is None else membership.role
        actions: tuple[str, ...] = ()
        if record.lifecycle == "active" and (
            membership is not None or membership_independent_enter
        ):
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
