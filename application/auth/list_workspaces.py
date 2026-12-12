"""List workspaces for the signed-in caller (#457, #583)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from domain.auth.models import WorkspaceMembership, WorkspaceRecord
from domain.auth.workspace_listing import (
    CREATE_WORKSPACE,
    WorkspaceListRow,
    build_workspace_list,
)


class _WorkspaceRegistry(Protocol):
    def list_workspaces(self) -> tuple[WorkspaceRecord, ...]: ...


class _MembershipStore(Protocol):
    def list_memberships(self, principal_id: str) -> tuple[WorkspaceMembership, ...]: ...


@dataclass(frozen=True, slots=True)
class WorkspaceListResult:
    """Page-level and per-row workspace list payload (#457)."""

    available_actions: tuple[str, ...]
    workspaces: tuple[WorkspaceListRow, ...]


def list_workspaces_for_caller(
    *,
    registry: _WorkspaceRegistry,
    memberships: _MembershipStore,
    principal_id: str,
    system_wide: bool,
    can_create: bool = False,
    membership_independent_enter: bool = False,
) -> WorkspaceListResult:
    """Return workspaces visible to *principal_id* with available actions.

    ``system_wide`` is decided by the HTTP/composition layer via
    ``system.workspaces.manage`` at system scope. ``can_create`` reflects
    ``system.workspaces.create``; when true, page action ``create_workspace``
    is returned and creator-owned rows are visible. Revoking create removes
    that visibility immediately. ``membership_independent_enter`` is set only
    for active System Admin (#509); manage alone never grants enter.
    """
    rows = build_workspace_list(
        workspaces=registry.list_workspaces(),
        memberships=memberships.list_memberships(principal_id),
        system_wide=system_wide,
        caller_user_id=principal_id,
        can_create=can_create,
        membership_independent_enter=membership_independent_enter,
    )
    page_actions: tuple[str, ...] = (CREATE_WORKSPACE,) if can_create else ()
    return WorkspaceListResult(available_actions=page_actions, workspaces=rows)
