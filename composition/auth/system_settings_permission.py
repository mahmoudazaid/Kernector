"""System settings permission helpers (#465)."""

from __future__ import annotations

from domain.auth.authorization import AuthScope, AuthorizationPolicy, RoleAssignments
from domain.auth.permissions import PERMISSION_CATALOG


def may_manage_system_settings(
    *,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
) -> bool:
    """Return whether the caller may manage deployment System AI settings."""
    return authz_policy.allows(
        assignments,
        "system.settings.manage",
        AuthScope.system(),
    )


def may_manage_system_users(
    *,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
) -> bool:
    """Return whether the caller may manage local users (#454)."""
    return authz_policy.allows(
        assignments,
        "system.users.manage",
        AuthScope.system(),
    )


def may_manage_system_workspaces(
    *,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
) -> bool:
    """Return whether the caller may list all workspaces (#457)."""
    return authz_policy.allows(
        assignments,
        "system.workspaces.manage",
        AuthScope.system(),
    )


def may_create_system_workspaces(
    *,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
) -> bool:
    """Return whether the caller may create workspaces (#583)."""
    return authz_policy.allows(
        assignments,
        "system.workspaces.create",
        AuthScope.system(),
    )


def effective_system_permissions(
    *,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
) -> tuple[str, ...]:
    """Return sorted permissions that are effective at ``AuthScope.system()``."""
    scope = AuthScope.system()
    granted = [
        permission
        for permission in PERMISSION_CATALOG
        if authz_policy.allows(assignments, permission, scope)
    ]
    return tuple(sorted(granted))
