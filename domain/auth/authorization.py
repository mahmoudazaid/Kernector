"""Scoped RBAC authorization policy (#456, #538, #563).

Evaluation is default-deny. Assignments are server-built: enabled system roles,
active membership roles + active permission schemes, and direct grants.
Trusted ``AuthScope`` comes from server-side resolution — never from client
claims.

Workspace membership roles resolve through ``workspace_schemes`` (#563), not
``ROLE_PERMISSIONS``. Direct grants expand through the same evaluator used by
``allows`` and effective-permission provenance.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Mapping, Protocol

from domain.auth.permissions import (
    PERMISSION_CATALOG,
    ROLE_PERMISSIONS,
    Permission,
    PermissionScheme,
    Role,
    SchemeBinding,
    WorkspaceRole,
)

ScopeKind = Literal["system", "workspace", "project"]
AssignmentScopeKind = Literal["system", "workspace"]
PermissionSourceType = Literal[
    "fixed_role", "permission_scheme", "direct_grant"
]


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
class AssignmentScope:
    """Trusted storage scope for custom roles and direct grants (#538)."""

    kind: AssignmentScopeKind
    workspace_id: str | None = None

    @staticmethod
    def system() -> AssignmentScope:
        return AssignmentScope(kind="system")

    @staticmethod
    def workspace(workspace_id: str) -> AssignmentScope:
        return AssignmentScope(kind="workspace", workspace_id=workspace_id)


@dataclass(frozen=True, slots=True)
class PermissionSource:
    """Typed provenance contributor for one effective permission (#538)."""

    type: PermissionSourceType
    id: str
    name: str | None
    scope: AssignmentScope


@dataclass(frozen=True, slots=True)
class DirectGrantHolding:
    """Direct permission grant retained with source identity (#538)."""

    permission: str
    scope: AssignmentScope


@dataclass(frozen=True, slots=True)
class RoleAssignments:
    """Server-side role and grant assignments for one principal.

    ``workspace_roles`` maps workspace id → active membership role only.
    ``workspace_schemes`` maps workspace id → active permission scheme for
    that membership (populated only for active memberships). Inactive
    memberships must not appear here. Workspace direct grants are similarly
    omitted by loaders when membership is inactive.
    """

    system_roles: tuple[Role, ...] = ()
    workspace_roles: Mapping[str, WorkspaceRole] = field(default_factory=dict)
    workspace_schemes: Mapping[str, PermissionScheme] = field(default_factory=dict)
    direct_grants: tuple[DirectGrantHolding, ...] = ()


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


def _permission_prefix_kind(permission: str) -> AssignmentScopeKind | Literal["project"] | None:
    if permission.startswith("system."):
        return "system"
    if permission.startswith("workspace."):
        return "workspace"
    if permission.startswith("project."):
        return "project"
    return None


def assignment_scope_compatible(permission: str, scope: AssignmentScope) -> bool:
    """Return whether *permission* may be stored under *scope* (#538)."""
    kind = _permission_prefix_kind(permission)
    if kind is None:
        return False
    if scope.kind == "system":
        return True
    if scope.kind == "workspace":
        return kind in ("workspace", "project") and bool(scope.workspace_id)
    return False


def _holding_applies_to_resource(
    permission: str, holding_scope: AssignmentScope, resource: AuthScope
) -> bool:
    """Whether a holding may contribute *permission* under *resource* AuthScope."""
    if not assignment_scope_compatible(permission, holding_scope):
        return False
    prefix = _permission_prefix_kind(permission)
    if prefix is None:
        return False
    if prefix == "system":
        return resource.kind == "system" and holding_scope.kind == "system"
    if prefix == "workspace":
        if resource.kind != "workspace" or not resource.workspace_id:
            return False
        if holding_scope.kind == "system":
            return True
        return holding_scope.workspace_id == resource.workspace_id
    if prefix == "project":
        if (
            resource.kind != "project"
            or not resource.workspace_id
            or not resource.project_id
        ):
            return False
        if holding_scope.kind == "system":
            return True
        return holding_scope.workspace_id == resource.workspace_id
    return False


def _fixed_role_sources(
    assignments: RoleAssignments,
    permission: str,
    resource: AuthScope,
    catalog: tuple[str, ...],
) -> list[PermissionSource]:
    """Contribute ``system_admin`` catalog-derived sources (#563, #509).

    Active ``system_admin`` receives every registered catalog permission.
    ``role_permissions`` is not consulted — grants follow the policy catalog.
    """
    sources: list[PermissionSource] = []
    for role in assignments.system_roles:
        if role != "system_admin":
            continue
        if permission not in catalog:
            continue
        # Fixed system_admin contributes only when resource AuthScope matches
        # the permission prefix (same as legacy matrix evaluation).
        if not _resource_scope_allows_permission(permission, resource):
            continue
        # system_admin is a system-scoped assignment; workspace.*/project.*
        # contribute globally on matching resource scopes only.
        sources.append(
            PermissionSource(
                type="fixed_role",
                id=role,
                name=role,
                scope=AssignmentScope.system(),
            )
        )
    return sources


def _permission_scheme_sources(
    assignments: RoleAssignments,
    permission: str,
    resource: AuthScope,
) -> list[PermissionSource]:
    """Contribute active-scheme bindings for the resource workspace (#563)."""
    if not resource.workspace_id:
        return []
    if not _resource_scope_allows_permission(permission, resource):
        return []
    workspace_role = assignments.workspace_roles.get(resource.workspace_id)
    if workspace_role is None:
        return []
    scheme = assignments.workspace_schemes.get(resource.workspace_id)
    if scheme is None:
        return []
    if permission not in scheme.permissions_for(workspace_role):
        return []
    return [
        PermissionSource(
            type="permission_scheme",
            id=scheme.scheme_id,
            name=workspace_role,
            scope=AssignmentScope.workspace(resource.workspace_id),
        )
    ]


def _resource_scope_allows_permission(permission: str, scope: AuthScope) -> bool:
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


@dataclass(frozen=True, slots=True)
class CatalogAuthorizationPolicy:
    """Default-deny evaluator over role matrix, schemes, and direct grants."""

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
        if not _resource_scope_allows_permission(permission, scope):
            return False
        effective = evaluate_effective_permissions(self, assignments, scope)
        return permission in effective


def evaluate_effective_permissions(
    policy: CatalogAuthorizationPolicy | AuthorizationPolicy,
    assignments: RoleAssignments,
    scope: AuthScope,
) -> dict[str, tuple[PermissionSource, ...]]:
    """Return deduplicated permissions with all typed provenance sources.

    Canonical evaluator shared by ``allows`` and HTTP effective-permission reads.
    """
    catalog = getattr(policy, "catalog", PERMISSION_CATALOG)
    result: dict[str, tuple[PermissionSource, ...]] = {}

    for permission in catalog:
        sources: list[PermissionSource] = []
        sources.extend(_fixed_role_sources(assignments, permission, scope, catalog))
        sources.extend(_permission_scheme_sources(assignments, permission, scope))
        for grant in assignments.direct_grants:
            if grant.permission != permission:
                continue
            if not _holding_applies_to_resource(permission, grant.scope, scope):
                continue
            sources.append(
                PermissionSource(
                    type="direct_grant",
                    id=permission,
                    name=None,
                    scope=grant.scope,
                )
            )
        if sources:
            # Deduplicate identical sources while preserving order.
            seen: set[PermissionSource] = set()
            unique: list[PermissionSource] = []
            for source in sources:
                if source in seen:
                    continue
                seen.add(source)
                unique.append(source)
            result[permission] = tuple(unique)
    return result


__all__ = [
    "AssignmentScope",
    "AssignmentScopeKind",
    "AuthScope",
    "AuthorizationPolicy",
    "CatalogAuthorizationPolicy",
    "DirectGrantHolding",
    "PermissionScheme",
    "PermissionSource",
    "PermissionSourceType",
    "RoleAssignments",
    "SchemeBinding",
    "ScopeKind",
    "assignment_scope_compatible",
    "evaluate_effective_permissions",
]
