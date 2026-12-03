"""Authorize custom-role and direct-grant mutations (#538)."""

from __future__ import annotations

from domain.auth.authorization import (
    AssignmentScope,
    AuthScope,
    AuthorizationPolicy,
    CatalogAuthorizationPolicy,
    PermissionSource,
    RoleAssignments,
    assignment_scope_compatible,
    evaluate_effective_permissions,
)


class GrantMutationDenied(PermissionError):
    """Actor may not perform the custom-role or grant mutation."""


class RoleInUse(Exception):
    """Custom role still has assignments and cannot be deleted."""


class RbacConflictError(Exception):
    """RBAC write conflict (e.g. duplicate custom-role name in scope)."""


def _manage_permission_for(scope: AssignmentScope) -> str:
    if scope.kind == "system":
        return "system.users.manage"
    return "workspace.memberships.manage"


def _manage_auth_scope(scope: AssignmentScope) -> AuthScope:
    if scope.kind == "system":
        return AuthScope.system()
    assert scope.workspace_id
    return AuthScope.workspace(scope.workspace_id)


def assert_may_manage_grants(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    scope: AssignmentScope,
) -> None:
    """Raise when actor lacks manage permission for *scope*."""
    if not policy.allows(
        assignments, _manage_permission_for(scope), _manage_auth_scope(scope)
    ):
        raise GrantMutationDenied("grant mutation not permitted")


def _assert_may_manage(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    scope: AssignmentScope,
) -> None:
    assert_may_manage_grants(policy, assignments, scope)


def _sources_for_permission(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    permission: str,
    *,
    probe_workspace_id: str | None,
) -> tuple[PermissionSource, ...]:
    """Collect provenance sources without inventing a project id for project.*."""
    if permission.startswith("system."):
        resource = AuthScope.system()
    elif permission.startswith("workspace."):
        workspace_id = probe_workspace_id or "_delegate_"
        resource = AuthScope.workspace(workspace_id)
    elif permission.startswith("project."):
        # Inspect holdings directly — never invent a project id.
        return _project_permission_sources(policy, assignments, permission)
    else:
        return ()
    effective = evaluate_effective_permissions(policy, assignments, resource)
    return effective.get(permission, ())


def _project_permission_sources(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    permission: str,
) -> tuple[PermissionSource, ...]:
    catalog = getattr(policy, "catalog", ())
    if permission not in catalog:
        return ()
    role_permissions = getattr(
        policy, "role_permissions", CatalogAuthorizationPolicy().role_permissions
    )
    sources: list[PermissionSource] = []
    for role in assignments.system_roles:
        if role == "system_admin" and permission in role_permissions.get(role, ()):
            sources.append(
                PermissionSource(
                    type="fixed_role",
                    id=role,
                    name=role,
                    scope=AssignmentScope.system(),
                )
            )
    for workspace_id, workspace_role in assignments.workspace_roles.items():
        if permission in role_permissions.get(workspace_role, ()):
            sources.append(
                PermissionSource(
                    type="fixed_role",
                    id=workspace_role,
                    name=workspace_role,
                    scope=AssignmentScope.workspace(workspace_id),
                )
            )
    for holding in assignments.custom_roles:
        if permission not in holding.permissions:
            continue
        if not assignment_scope_compatible(permission, holding.scope):
            continue
        sources.append(
            PermissionSource(
                type="custom_role",
                id=holding.role_id,
                name=holding.role_name,
                scope=holding.scope,
            )
        )
    for grant in assignments.direct_grants:
        if grant.permission != permission:
            continue
        if not assignment_scope_compatible(permission, grant.scope):
            continue
        sources.append(
            PermissionSource(
                type="direct_grant",
                id=permission,
                name=None,
                scope=grant.scope,
            )
        )
    return tuple(sources)


def actor_holds_for_delegation(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    permission: str,
    *,
    target_scope: AssignmentScope,
) -> bool:
    """Return whether actor may delegate *permission* into *target_scope*."""
    if permission.startswith("system.") and target_scope.kind != "system":
        return False
    if not assignment_scope_compatible(permission, target_scope):
        return False
    probe_ws = target_scope.workspace_id if target_scope.kind == "workspace" else None
    sources = _sources_for_permission(
        policy, assignments, permission, probe_workspace_id=probe_ws
    )
    if target_scope.kind == "system":
        return any(source.scope.kind == "system" for source in sources)
    return any(
        source.scope.kind == "system"
        or (
            source.scope.kind == "workspace"
            and source.scope.workspace_id == target_scope.workspace_id
        )
        for source in sources
    )


def _assert_permissions_compatible(
    scope: AssignmentScope, permissions: tuple[str, ...]
) -> None:
    for permission in permissions:
        if not assignment_scope_compatible(permission, scope):
            raise GrantMutationDenied(
                f"permission {permission} incompatible with scope {scope.kind}"
            )


def _assert_can_delegate_all(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    *,
    scope: AssignmentScope,
    permissions: tuple[str, ...],
) -> None:
    for permission in permissions:
        if not actor_holds_for_delegation(
            policy, assignments, permission, target_scope=scope
        ):
            raise GrantMutationDenied(
                f"cannot delegate permission {permission}"
            )


def assert_can_create_custom_role(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    *,
    actor_user_id: str,
    scope: AssignmentScope,
    permissions: tuple[str, ...],
) -> None:
    del actor_user_id
    _assert_may_manage(policy, assignments, scope)
    _assert_permissions_compatible(scope, permissions)
    _assert_can_delegate_all(
        policy, assignments, scope=scope, permissions=permissions
    )


def assert_can_update_custom_role(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    *,
    actor_user_id: str,
    scope: AssignmentScope,
    permissions: tuple[str, ...],
) -> None:
    assert_can_create_custom_role(
        policy,
        assignments,
        actor_user_id=actor_user_id,
        scope=scope,
        permissions=permissions,
    )


def assert_can_delete_custom_role(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    *,
    actor_user_id: str,
    scope: AssignmentScope,
    assignment_count: int,
) -> None:
    del actor_user_id
    _assert_may_manage(policy, assignments, scope)
    if assignment_count > 0:
        raise RoleInUse("role_in_use")


def assert_can_assign_custom_role(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    *,
    actor_user_id: str,
    target_user_id: str,
    target_user_active: bool,
    role_scope: AssignmentScope,
    assignment_scope: AssignmentScope,
    role_permissions: tuple[str, ...],
    membership_active: bool | None,
) -> None:
    _assert_may_manage(policy, assignments, assignment_scope)
    if role_scope != assignment_scope:
        raise GrantMutationDenied("assignment scope must equal role scope")
    if not target_user_active:
        raise GrantMutationDenied("target user must be active")
    if assignment_scope.kind == "workspace" and membership_active is not True:
        raise GrantMutationDenied("target membership must be active")
    _assert_can_delegate_all(
        policy, assignments, scope=assignment_scope, permissions=role_permissions
    )
    if actor_user_id == target_user_id:
        # Adding a custom role to self is an escalation if it adds capability.
        raise GrantMutationDenied("cannot escalate own capabilities")


def assert_can_unassign_custom_role(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    *,
    actor_user_id: str,
    target_user_id: str,
    role_scope: AssignmentScope,
) -> None:
    del actor_user_id, target_user_id
    # Self-unassign and manager unassign both allowed when manage held.
    _assert_may_manage(policy, assignments, role_scope)


def assert_can_direct_grant(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    *,
    actor_user_id: str,
    target_user_id: str,
    target_user_active: bool,
    permission: str,
    scope: AssignmentScope,
    membership_active: bool | None,
) -> None:
    _assert_may_manage(policy, assignments, scope)
    if not target_user_active:
        raise GrantMutationDenied("target user must be active")
    if scope.kind == "workspace" and membership_active is not True:
        raise GrantMutationDenied("target membership must be active")
    _assert_permissions_compatible(scope, (permission,))
    if not actor_holds_for_delegation(
        policy, assignments, permission, target_scope=scope
    ):
        raise GrantMutationDenied(f"cannot delegate permission {permission}")
    if actor_user_id == target_user_id:
        raise GrantMutationDenied("cannot escalate own capabilities")


def assert_can_direct_revoke(
    policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    *,
    actor_user_id: str,
    target_user_id: str,
    permission: str,
    scope: AssignmentScope,
) -> None:
    del actor_user_id, target_user_id, permission
    # Self-revoke allowed; manage still required.
    _assert_may_manage(policy, assignments, scope)
