"""Application use cases for permission schemes and direct grants (#563)."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass

from domain.auth.authorization import (
    AssignmentScope,
    AuthScope,
    AuthorizationPolicy,
    PermissionScheme,
    evaluate_effective_permissions,
)
from domain.auth.grant_mutations import (
    GrantMutationDenied,
    assert_can_direct_grant,
    assert_can_direct_revoke,
    assert_may_manage_grants,
)
from domain.auth.models import PermissionGrant
from domain.auth.rbac_uow import RbacUnitOfWork


@dataclass(frozen=True, slots=True)
class EffectivePermissionView:
    permission: str
    sources: tuple[dict[str, object], ...]


def _scope_snapshot(scope: AssignmentScope) -> dict[str, object]:
    return {"kind": scope.kind, "workspace_id": scope.workspace_id}


def _membership_active(
    uow: RbacUnitOfWork, principal_id: str, scope: AssignmentScope
) -> bool | None:
    if scope.kind != "workspace":
        return None
    assert scope.workspace_id
    membership = uow.get_membership(principal_id, scope.workspace_id)
    return membership is not None and membership.status == "active"


def _assert_may_read_system_schemes(
    policy: AuthorizationPolicy,
    assignments,
) -> None:
    if not policy.allows(
        assignments, "system.workspaces.manage", AuthScope.system()
    ):
        raise GrantMutationDenied("scheme read not permitted")


@dataclass(frozen=True, slots=True)
class RbacMutations:
    """Orchestrate RBAC reads/mutations inside one unit of work."""

    open_uow: Callable[[], AbstractContextManager[RbacUnitOfWork]]
    policy: AuthorizationPolicy
    open_read_uow: Callable[[], AbstractContextManager[RbacUnitOfWork]] | None = None

    def _read_uow(self) -> AbstractContextManager[RbacUnitOfWork]:
        if self.open_read_uow is not None:
            return self.open_read_uow()
        return self.open_uow()

    def list_permission_schemes(
        self, *, actor_user_id: str
    ) -> tuple[PermissionScheme, ...]:
        with self._read_uow() as uow:
            actor = uow.load_assignments(actor_user_id)
            _assert_may_read_system_schemes(self.policy, actor)
            return uow.list_permission_schemes()

    def get_permission_scheme(
        self, *, actor_user_id: str, scheme_id: str
    ) -> PermissionScheme:
        with self._read_uow() as uow:
            actor = uow.load_assignments(actor_user_id)
            _assert_may_read_system_schemes(self.policy, actor)
            scheme = uow.get_permission_scheme(scheme_id)
            if scheme is None:
                raise LookupError("permission_scheme_not_found")
            return scheme

    def get_workspace_active_scheme(
        self, *, actor_user_id: str, workspace_id: str
    ) -> PermissionScheme:
        with self._read_uow() as uow:
            actor = uow.load_assignments(actor_user_id)
            assert_may_manage_grants(
                self.policy, actor, AssignmentScope.workspace(workspace_id)
            )
            scheme = uow.get_workspace_active_scheme(workspace_id)
            if scheme is None:
                raise LookupError("permission_scheme_not_found")
            return scheme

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
