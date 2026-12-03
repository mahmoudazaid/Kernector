"""Audit list permission helper (#450)."""

from __future__ import annotations

from domain.auth.authorization import AuthScope, AuthorizationPolicy, RoleAssignments


def may_read_system_audit(
    *,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
) -> bool:
    """Return whether the caller may list workspace audit events."""
    return authz_policy.allows(
        assignments,
        "system.audit.read",
        AuthScope.system(),
    )
