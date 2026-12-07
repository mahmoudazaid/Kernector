"""List workspaces for the signed-in caller (#457)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from domain.auth.models import WorkspaceMembership, WorkspaceRecord
from domain.auth.workspace_listing import WorkspaceListRow, build_workspace_list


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
) -> WorkspaceListResult:
    """Return workspaces visible to *principal_id* with available actions.

    ``system_wide`` is decided by the HTTP/composition layer via
    ``system.workspaces.manage`` at system scope. Page-level actions stay empty
    until sibling stories (#583+) register them.
    """
    rows = build_workspace_list(
        workspaces=registry.list_workspaces(),
        memberships=memberships.list_memberships(principal_id),
        system_wide=system_wide,
    )
    return WorkspaceListResult(available_actions=(), workspaces=rows)
