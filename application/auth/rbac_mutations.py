"""Application use cases for custom roles and direct grants (#538)."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass

from domain.auth.authorization import (
    AssignmentScope,
    AuthScope,
    AuthorizationPolicy,
    evaluate_effective_permissions,
)
from domain.auth.grant_mutations import (
    assert_can_assign_custom_role,
    assert_can_create_custom_role,
    assert_can_delete_custom_role,
    assert_can_direct_grant,
    assert_can_direct_revoke,
    assert_can_unassign_custom_role,
    assert_can_update_custom_role,
    assert_may_manage_grants,
)
from domain.auth.models import CustomRole, PermissionGrant
from domain.auth.rbac_uow import RbacUnitOfWork


@dataclass(frozen=True, slots=True)
class EffectivePermissionView:
    permission: str
    sources: tuple[dict[str, object], ...]


def _scope_snapshot(scope: AssignmentScope) -> dict[str, object]:
    return {"kind": scope.kind, "workspace_id": scope.workspace_id}


def _membership_active(uow: RbacUnitOfWork, principal_id: str, scope: AssignmentScope) -> bool | None:
    if scope.kind != "workspace":
        return None
    assert scope.workspace_id
    membership = uow.get_membership(principal_id, scope.workspace_id)
    return membership is not None and membership.status == "active"


def _scope_from_role(role: CustomRole) -> AssignmentScope:
    if role.scope_kind == "system":
        return AssignmentScope.system()
    return AssignmentScope.workspace(role.workspace_id or "")


def _require_role_in_scope(
    role: CustomRole | None, expected_scope: AssignmentScope | None
) -> CustomRole:
    if role is None:
        raise LookupError("custom_role_not_found")
    if expected_scope is not None and _scope_from_role(role) != expected_scope:
        raise LookupError("custom_role_not_found")
    return role


@dataclass(frozen=True, slots=True)
class RbacMutations:
    """Orchestrate RBAC mutations inside one unit of work."""

    open_uow: Callable[[], AbstractContextManager[RbacUnitOfWork]]
    policy: AuthorizationPolicy
    open_read_uow: Callable[[], AbstractContextManager[RbacUnitOfWork]] | None = None

    def _read_uow(self) -> AbstractContextManager[RbacUnitOfWork]:
        if self.open_read_uow is not None:
            return self.open_read_uow()
        return self.open_uow()

    def create_custom_role(
        self,
        *,
        actor_user_id: str,
        scope: AssignmentScope,
        name: str,
        permissions: tuple[str, ...],
    ) -> CustomRole:
        with self.open_uow() as uow:
            actor = uow.load_assignments(actor_user_id)
            assert_can_create_custom_role(
                self.policy,
                actor,
                actor_user_id=actor_user_id,
                scope=scope,
                permissions=permissions,
            )
            role = uow.create_custom_role(
                name=name, scope=scope, permissions=permissions
            )
            uow.append_audit(
                actor_principal_id=actor_user_id,
                action="custom_role.create",
                resource_type="custom_role",
                resource_id=role.role_id,
                target_principal_id=None,
                scope=scope,
                snapshot_json=json.dumps(
                    {
                        "name": role.name,
                        "permissions": list(role.permissions),
                        "scope": _scope_snapshot(scope),
                    }
                ),
            )
            return role

    def update_custom_role(
        self,
        *,
        actor_user_id: str,
        role_id: str,
        name: str | None = None,
        permissions: tuple[str, ...] | None = None,
        expected_scope: AssignmentScope | None = None,
    ) -> CustomRole:
        with self.open_uow() as uow:
            role = _require_role_in_scope(
                uow.get_custom_role(role_id), expected_scope
            )
            scope = _scope_from_role(role)
            actor = uow.load_assignments(actor_user_id)
            next_permissions = permissions if permissions is not None else role.permissions
            assert_can_update_custom_role(
                self.policy,
                actor,
                actor_user_id=actor_user_id,
                scope=scope,
                permissions=next_permissions,
            )
            updated = uow.update_custom_role(
                role_id, name=name, permissions=permissions
            )
            uow.append_audit(
                actor_principal_id=actor_user_id,
                action="custom_role.update",
                resource_type="custom_role",
                resource_id=role_id,
                target_principal_id=None,
                scope=scope,
                snapshot_json=json.dumps(
                    {
                        "name": updated.name,
                        "permissions": list(updated.permissions),
                        "scope": _scope_snapshot(scope),
                    }
                ),
            )
            return updated

    def delete_custom_role(
        self,
        *,
        actor_user_id: str,
        role_id: str,
        expected_scope: AssignmentScope | None = None,
    ) -> None:
        with self.open_uow() as uow:
            role = _require_role_in_scope(
                uow.get_custom_role(role_id), expected_scope
            )
            scope = _scope_from_role(role)
            actor = uow.load_assignments(actor_user_id)
            assert_can_delete_custom_role(
                self.policy,
                actor,
                actor_user_id=actor_user_id,
                scope=scope,
                assignment_count=uow.count_role_assignments(role_id),
            )
            uow.delete_custom_role(role_id)
            uow.append_audit(
                actor_principal_id=actor_user_id,
                action="custom_role.delete",
                resource_type="custom_role",
                resource_id=role_id,
                target_principal_id=None,
                scope=scope,
                snapshot_json=json.dumps(
                    {
                        "name": role.name,
                        "permissions": list(role.permissions),
                        "scope": _scope_snapshot(scope),
                    }
                ),
            )

    def assign_custom_role(
        self,
        *,
        actor_user_id: str,
        role_id: str,
        target_user_id: str,
        expected_scope: AssignmentScope | None = None,
    ) -> CustomRole:
        with self.open_uow() as uow:
            role = _require_role_in_scope(
                uow.get_custom_role(role_id), expected_scope
            )
            scope = _scope_from_role(role)
            target = uow.get_user(target_user_id)
            if target is None:
                raise LookupError("user_not_found")
            actor = uow.load_assignments(actor_user_id)
            assert_can_assign_custom_role(
                self.policy,
                actor,
                actor_user_id=actor_user_id,
                target_user_id=target_user_id,
                target_user_active=target.status == "active",
                role_scope=scope,
                assignment_scope=scope,
                role_permissions=role.permissions,
                membership_active=_membership_active(uow, target_user_id, scope),
            )
            _, created = uow.assign_custom_role(role_id, target_user_id)
            if created:
                uow.append_audit(
                    actor_principal_id=actor_user_id,
                    action="custom_role.assign",
                    resource_type="custom_role",
                    resource_id=role_id,
                    target_principal_id=target_user_id,
                    scope=scope,
                    snapshot_json=json.dumps(
                        {
                            "name": role.name,
                            "permissions": list(role.permissions),
                            "scope": _scope_snapshot(scope),
                        }
                    ),
                )
            return role

    def unassign_custom_role(
        self,
        *,
        actor_user_id: str,
        role_id: str,
        target_user_id: str,
        expected_scope: AssignmentScope | None = None,
    ) -> None:
        with self.open_uow() as uow:
            role = _require_role_in_scope(
                uow.get_custom_role(role_id), expected_scope
            )
            scope = _scope_from_role(role)
            actor = uow.load_assignments(actor_user_id)
            assert_can_unassign_custom_role(
                self.policy,
                actor,
                actor_user_id=actor_user_id,
                target_user_id=target_user_id,
                role_scope=scope,
            )
            removed = uow.unassign_custom_role(role_id, target_user_id)
            if removed:
                uow.append_audit(
                    actor_principal_id=actor_user_id,
                    action="custom_role.unassign",
                    resource_type="custom_role",
                    resource_id=role_id,
                    target_principal_id=target_user_id,
                    scope=scope,
                    snapshot_json=json.dumps(
                        {
                            "name": role.name,
                            "permissions": list(role.permissions),
                            "scope": _scope_snapshot(scope),
                        }
                    ),
                )

    def grant_permission(
        self,
        *,
        actor_user_id: str,
        target_user_id: str,
        permission: str,
        scope: AssignmentScope,
    ) -> PermissionGrant:
        with self.open_uow() as uow:
            target = uow.get_user(target_user_id)
            if target is None:
                raise LookupError("user_not_found")
            actor = uow.load_assignments(actor_user_id)
            assert_can_direct_grant(
                self.policy,
                actor,
                actor_user_id=actor_user_id,
                target_user_id=target_user_id,
                target_user_active=target.status == "active",
                permission=permission,
                scope=scope,
                membership_active=_membership_active(uow, target_user_id, scope),
            )
            grant, created = uow.grant_permission(target_user_id, permission, scope)
            if created:
                uow.append_audit(
                    actor_principal_id=actor_user_id,
                    action="permission.grant",
                    resource_type="permission_grant",
                    resource_id=permission,
                    target_principal_id=target_user_id,
                    scope=scope,
                    snapshot_json=json.dumps(
                        {
                            "permission": permission,
                            "scope": _scope_snapshot(scope),
                        }
                    ),
                )
            return grant

    def revoke_permission(
        self,
        *,
        actor_user_id: str,
        target_user_id: str,
        permission: str,
        scope: AssignmentScope,
    ) -> None:
        with self.open_uow() as uow:
            actor = uow.load_assignments(actor_user_id)
            assert_can_direct_revoke(
                self.policy,
                actor,
                actor_user_id=actor_user_id,
                target_user_id=target_user_id,
                permission=permission,
                scope=scope,
            )
            removed = uow.revoke_permission(target_user_id, permission, scope)
            if removed:
                uow.append_audit(
                    actor_principal_id=actor_user_id,
                    action="permission.revoke",
                    resource_type="permission_grant",
                    resource_id=permission,
                    target_principal_id=target_user_id,
                    scope=scope,
                    snapshot_json=json.dumps(
                        {
                            "permission": permission,
                            "scope": _scope_snapshot(scope),
                        }
                    ),
                )

    def list_custom_roles(
        self, *, actor_user_id: str, scope: AssignmentScope
    ) -> tuple[CustomRole, ...]:
        with self._read_uow() as uow:
            actor = uow.load_assignments(actor_user_id)
            assert_may_manage_grants(self.policy, actor, scope)
            return uow.list_custom_roles(scope)

    def list_role_assignment_principals(
        self,
        *,
        actor_user_id: str,
        role_id: str,
        expected_scope: AssignmentScope,
    ) -> tuple[tuple[str, str, str], ...]:
        with self._read_uow() as uow:
            actor = uow.load_assignments(actor_user_id)
            assert_may_manage_grants(self.policy, actor, expected_scope)
            role = _require_role_in_scope(
                uow.get_custom_role(role_id), expected_scope
            )
            _ = role
            return uow.list_role_assignment_principals(role_id)

    def effective_permissions(
        self,
        *,
        actor_user_id: str,
        target_user_id: str,
        scope: AssignmentScope,
        resource_scope: AuthScope,
    ) -> tuple[EffectivePermissionView, ...]:
        with self._read_uow() as uow:
            actor = uow.load_assignments(actor_user_id)
            if actor_user_id != target_user_id:
                assert_may_manage_grants(self.policy, actor, scope)
            target = uow.get_user(target_user_id)
            if target is None:
                raise LookupError("user_not_found")
            assignments = uow.load_assignments(target_user_id)
            effective = evaluate_effective_permissions(
                self.policy, assignments, resource_scope
            )
            views: list[EffectivePermissionView] = []
            for permission, sources in sorted(effective.items()):
                views.append(
                    EffectivePermissionView(
                        permission=permission,
                        sources=tuple(
                            {
                                "type": source.type,
                                "id": source.id,
                                "name": source.name,
                                "scope": {
                                    "kind": source.scope.kind,
                                    "workspace_id": source.scope.workspace_id,
                                },
                            }
                            for source in sources
                        ),
                    )
                )
            return tuple(views)
