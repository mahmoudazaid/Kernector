"""Dual-check: project isolation gate + RBAC permission (#456)."""

from __future__ import annotations

from domain.auth.authorization import AuthScope, AuthorizationPolicy, RoleAssignments
from domain.project.access import ProjectAccessCaller, ProjectAccessPolicy


def may_access_project(
    *,
    access_policy: ProjectAccessPolicy,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    caller: ProjectAccessCaller,
    project_id: str,
    permission: str,
) -> bool:
    """Return True only when both ``can_read`` and *permission* succeed.

    *permission* must be ``project.read`` or ``project.write`` and is always
    evaluated with an explicit project scope.
    """
    if not access_policy.can_read(caller, project_id):
        return False
    scope = AuthScope.project(caller.workspace_id, project_id)
    return authz_policy.allows(assignments, permission, scope)


def may_manage_workspace_projects(
    *,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    workspace_id: str,
) -> bool:
    """Return whether the caller may create/manage projects in *workspace_id*."""
    return authz_policy.allows(
        assignments,
        "workspace.projects.manage",
        AuthScope.workspace(workspace_id),
    )


def may_manage_ai_settings(
    *,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    workspace_id: str,
) -> bool:
    """Return whether the caller may manage workspace AI settings in *workspace_id*.

    Consumes existing ``workspace.ai_settings.manage`` from the #456 catalog.
    Callers must already have a resolved trusted workspace (#447); this helper
    does not bypass workspace selection.
    """
    return authz_policy.allows(
        assignments,
        "workspace.ai_settings.manage",
        AuthScope.workspace(workspace_id),
    )
