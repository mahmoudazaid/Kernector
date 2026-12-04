"""Composition wiring for RoleAssignments and AuthorizationPolicy (#456, #563)."""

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
    """Load system/workspace roles plus active custom roles and direct grants.

    Workspace-scoped custom roles and direct grants are omitted when membership
    is inactive, revoked, or foreign to the grant's workspace (#538).
    Non-UoW fallbacks omit workspace_schemes (fail-closed for workspace perms).
    """
    # Prefer a read session so authorization never takes BEGIN IMMEDIATE.
    if hasattr(store, "rbac_read_session"):
        with store.rbac_read_session() as uow:  # type: ignore[union-attr]
            return uow.load_assignments(user_id)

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
