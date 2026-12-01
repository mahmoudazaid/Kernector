"""Composition wiring for RoleAssignments and AuthorizationPolicy (#456)."""

from __future__ import annotations

from domain.auth.authorization import (
    AuthorizationPolicy,
    CatalogAuthorizationPolicy,
    RoleAssignments,
)
from domain.auth.permissions import Role, WorkspaceRole
from domain.auth.ports import LocalAuthStore, MembershipStore, SystemRoleStore

_WORKSPACE_ROLES = frozenset({"workspace_admin", "member", "viewer"})


def build_authorization_policy() -> AuthorizationPolicy:
    """Return the shared catalog-backed authorization policy."""
    return CatalogAuthorizationPolicy()


def load_role_assignments(
    store: MembershipStore | SystemRoleStore | LocalAuthStore,
    user_id: str,
) -> RoleAssignments:
    """Load enabled system roles and active workspace membership roles."""
    system_roles: list[Role] = []
    if hasattr(store, "get_system_role"):
        role = store.get_system_role(user_id)  # type: ignore[union-attr]
        if (
            role is not None
            and role.role == "system_admin"
            and role.status == "active"
        ):
            user = store.get_user(user_id) if hasattr(store, "get_user") else None  # type: ignore[union-attr]
            if user is None or user.status == "active":
                system_roles.append("system_admin")

    workspace_roles: dict[str, WorkspaceRole] = {}
    for membership in store.list_memberships(user_id):  # type: ignore[union-attr]
        if membership.status != "active":
            continue
        if membership.role not in _WORKSPACE_ROLES:
            continue
        workspace_roles[membership.workspace_id] = membership.role  # type: ignore[assignment]

    return RoleAssignments(
        system_roles=tuple(system_roles),
        workspace_roles=workspace_roles,
    )
