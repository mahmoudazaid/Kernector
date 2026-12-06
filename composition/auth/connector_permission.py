"""Workspace connector permission helpers (#567 / #496 Story A)."""

from __future__ import annotations

from domain.auth.authorization import AuthScope, AuthorizationPolicy, RoleAssignments


def may_manage_workspace_connectors(
    *,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    workspace_id: str,
) -> bool:
    """Return whether the caller may mutate Hub connector configuration."""
    return authz_policy.allows(
        assignments,
        "workspace.connectors.manage",
        AuthScope.workspace(workspace_id),
    )


def may_read_safe_workspace_jira_status(
    *,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    workspace_id: str,
) -> bool:
    """Return whether the caller may read safe Hub Jira status for *workspace_id*.

    Matches Hub access today: any active workspace member (viewer+) or a
    ``system_admin`` acting with catalog grants. Configuration writes still
    require :func:`may_manage_workspace_connectors`.
    """
    if workspace_id in assignments.workspace_roles:
        return True
    return authz_policy.allows(
        assignments,
        "project.read",
        AuthScope.project(workspace_id, "_hub"),
    )
