"""Scoped RBAC authorization policy (#456).

Evaluation is default-deny. Assignments are server-built: enabled system roles
plus active membership roles keyed by workspace id. Trusted ``AuthScope`` comes
from server-side resolution — never from client claims.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Mapping, Protocol

from domain.auth.permissions import (
    PERMISSION_CATALOG,
    ROLE_PERMISSIONS,
    Permission,
    Role,
    WorkspaceRole,
)

ScopeKind = Literal["system", "workspace", "project"]


@dataclass(frozen=True, slots=True)
class AuthScope:
    """Trusted resource scope for a permission check."""

    kind: ScopeKind
    workspace_id: str | None = None
    project_id: str | None = None

    @staticmethod
    def system() -> AuthScope:
        return AuthScope(kind="system")

    @staticmethod
    def workspace(workspace_id: str) -> AuthScope:
        return AuthScope(kind="workspace", workspace_id=workspace_id)

    @staticmethod
    def project(workspace_id: str, project_id: str) -> AuthScope:
        return AuthScope(
            kind="project", workspace_id=workspace_id, project_id=project_id
        )


@dataclass(frozen=True, slots=True)
class RoleAssignments:
    """Server-side role assignments for one principal.

    ``workspace_roles`` maps workspace id → active membership role only.
    Inactive memberships must not appear here.
    """

    system_roles: tuple[Role, ...] = ()
    workspace_roles: Mapping[str, WorkspaceRole] = field(default_factory=dict)


class AuthorizationPolicy(Protocol):
    """Shared authorization seam for system/workspace/project actions (#456)."""

    def allows(
        self,
        assignments: RoleAssignments,
        permission: str,
        scope: AuthScope,
    ) -> bool:
        """Return whether *assignments* grant *permission* in *scope*."""
        ...


@dataclass(frozen=True, slots=True)
class CatalogAuthorizationPolicy:
    """Default-deny evaluator over an explicit role → permission matrix."""

    role_permissions: Mapping[Role, tuple[Permission, ...]] = field(
        default_factory=lambda: ROLE_PERMISSIONS
    )
    catalog: tuple[str, ...] = PERMISSION_CATALOG

    def allows(
        self,
        assignments: RoleAssignments,
        permission: str,
        scope: AuthScope,
    ) -> bool:
        if permission not in self.catalog:
            return False
        if not self._scope_allows_permission(permission, scope):
            return False
        granted = self._permissions_for(assignments, scope)
        return permission in granted

    def _scope_allows_permission(self, permission: str, scope: AuthScope) -> bool:
        if permission.startswith("system."):
            return scope.kind == "system"
        if permission.startswith("workspace."):
            return scope.kind == "workspace" and bool(scope.workspace_id)
        if permission.startswith("project."):
            return (
                scope.kind == "project"
                and bool(scope.workspace_id)
                and bool(scope.project_id)
            )
        return False

    def _permissions_for(
        self, assignments: RoleAssignments, scope: AuthScope
    ) -> set[str]:
        granted: set[str] = set()
        for role in assignments.system_roles:
            if role == "system_admin":
                granted.update(self.role_permissions.get(role, ()))
        if scope.workspace_id:
            workspace_role = assignments.workspace_roles.get(scope.workspace_id)
            if workspace_role is not None:
                granted.update(self.role_permissions.get(workspace_role, ()))
        return granted
