"""SQLite RBAC unit-of-work session (#538)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

from domain.auth.authorization import (
    AssignmentScope,
    CustomRoleHolding,
    DirectGrantHolding,
    RoleAssignments,
)
from domain.auth.models import (
    CustomRole,
    CustomRoleAssignment,
    PermissionGrant,
    RbacAuditEvent,
    StoredUser,
    SYSTEM_ADMIN_ROLE,
    WorkspaceMembership,
)
from domain.auth.grant_mutations import RbacConflictError
from domain.auth.rbac_ids import new_custom_role_id, new_rbac_audit_event_id
from infrastructure.auth.errors import AuthStoreError, UserNotFoundError


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _scope_key(scope: AssignmentScope) -> str:
    if scope.kind == "system":
        return ""
    assert scope.workspace_id
    return scope.workspace_id


def _scope_parts(scope: AssignmentScope) -> tuple[str, str | None, str]:
    return scope.kind, scope.workspace_id, _scope_key(scope)


class SqlRbacUnitOfWork:
    """Connection-bound RBAC operations for one BEGIN IMMEDIATE transaction."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def load_assignments(self, user_id: str) -> RoleAssignments:
        system_roles: list = []
        role = self._fetch_system_role(user_id)
        user = self.get_user(user_id)
        if (
            role is not None
            and role.role == SYSTEM_ADMIN_ROLE
            and role.status == "active"
            and (user is None or user.status == "active")
        ):
            system_roles.append("system_admin")

        workspace_roles: dict[str, str] = {}
        active_workspaces: set[str] = set()
        for membership in self._list_memberships(user_id):
            if membership.status != "active":
                continue
            if membership.role not in {"workspace_admin", "member", "viewer"}:
                continue
            workspace_roles[membership.workspace_id] = membership.role
            active_workspaces.add(membership.workspace_id)

        custom_roles: list[CustomRoleHolding] = []
        for row in self._connection.execute(
            "SELECT a.role_id, r.name, r.permissions_json, a.scope_kind, "
            "a.workspace_id "
            "FROM auth_custom_role_assignments a "
            "JOIN auth_custom_roles r ON r.role_id = a.role_id "
            "WHERE a.principal_id = ?",
            (user_id,),
        ).fetchall():
            scope = self._assignment_scope(row["scope_kind"], row["workspace_id"])
            if scope.kind == "workspace":
                if scope.workspace_id not in active_workspaces:
                    continue
            permissions = tuple(json.loads(row["permissions_json"]))
            custom_roles.append(
                CustomRoleHolding(
                    role_id=row["role_id"],
                    role_name=row["name"],
                    permissions=permissions,
                    scope=scope,
                )
            )

        direct_grants: list[DirectGrantHolding] = []
        for row in self._connection.execute(
            "SELECT permission, scope_kind, workspace_id "
            "FROM auth_permission_grants WHERE principal_id = ?",
            (user_id,),
        ).fetchall():
            scope = self._assignment_scope(row["scope_kind"], row["workspace_id"])
            if scope.kind == "workspace":
                if scope.workspace_id not in active_workspaces:
                    continue
            direct_grants.append(
                DirectGrantHolding(permission=row["permission"], scope=scope)
            )

        return RoleAssignments(
            system_roles=tuple(system_roles),
            workspace_roles=workspace_roles,  # type: ignore[arg-type]
            custom_roles=tuple(custom_roles),
            direct_grants=tuple(direct_grants),
        )

    def get_user(self, user_id: str) -> StoredUser | None:
        row = self._connection.execute(
            "SELECT user_id, username, password_hash, created_at, updated_at, "
            "status FROM auth_users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row is None:
            return None
        return StoredUser(
            user_id=row["user_id"],
            username=row["username"],
            password_hash=row["password_hash"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            status=row["status"],
        )

    def get_membership(
        self, principal_id: str, workspace_id: str
    ) -> WorkspaceMembership | None:
        row = self._connection.execute(
            "SELECT principal_id, workspace_id, role, status "
            "FROM auth_workspace_memberships "
            "WHERE principal_id = ? AND workspace_id = ?",
            (principal_id, workspace_id),
        ).fetchone()
        if row is None:
            return None
        return WorkspaceMembership(
            principal_id=row["principal_id"],
            workspace_id=row["workspace_id"],
            role=row["role"],
            status=row["status"],
        )

    def get_custom_role(self, role_id: str) -> CustomRole | None:
        row = self._connection.execute(
            "SELECT role_id, name, scope_kind, workspace_id, permissions_json, "
            "created_at, updated_at FROM auth_custom_roles WHERE role_id = ?",
            (role_id,),
        ).fetchone()
        if row is None:
            return None
        return self._role_from_row(row)

    def list_custom_roles(self, scope: AssignmentScope) -> tuple[CustomRole, ...]:
        kind, workspace_id, scope_key = _scope_parts(scope)
        rows = self._connection.execute(
            "SELECT role_id, name, scope_kind, workspace_id, permissions_json, "
            "created_at, updated_at FROM auth_custom_roles "
            "WHERE scope_kind = ? AND scope_key = ? ORDER BY name",
            (kind, scope_key),
        ).fetchall()
        return tuple(self._role_from_row(row) for row in rows)

    def count_role_assignments(self, role_id: str) -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) AS n FROM auth_custom_role_assignments "
            "WHERE role_id = ?",
            (role_id,),
        ).fetchone()
        return int(row["n"] if row is not None else 0)

    def list_role_assignment_principals(
        self, role_id: str
    ) -> tuple[tuple[str, str, str], ...]:
        rows = self._connection.execute(
            "SELECT a.principal_id, u.username, a.assigned_at "
            "FROM auth_custom_role_assignments a "
            "JOIN auth_users u ON u.user_id = a.principal_id "
            "WHERE a.role_id = ? "
            "ORDER BY u.username COLLATE NOCASE",
            (role_id,),
        ).fetchall()
        return tuple(
            (row["principal_id"], row["username"], row["assigned_at"])
            for row in rows
        )

    def create_custom_role(
        self,
        *,
        name: str,
        scope: AssignmentScope,
        permissions: tuple[str, ...],
    ) -> CustomRole:
        role_id = new_custom_role_id()
        now = _now()
        kind, workspace_id, scope_key = _scope_parts(scope)
        try:
            self._connection.execute(
                "INSERT INTO auth_custom_roles ("
                "role_id, name, scope_kind, workspace_id, scope_key, "
                "permissions_json, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    role_id,
                    name,
                    kind,
                    workspace_id,
                    scope_key,
                    json.dumps(list(permissions)),
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as error:
            raise RbacConflictError(
                f"custom role name {name!r} already exists in scope"
            ) from error
        except sqlite3.Error as error:
            raise AuthStoreError("could not create custom role") from error
        role = self.get_custom_role(role_id)
        assert role is not None
        return role

    def update_custom_role(
        self,
        role_id: str,
        *,
        name: str | None,
        permissions: tuple[str, ...] | None,
    ) -> CustomRole:
        existing = self.get_custom_role(role_id)
        if existing is None:
            raise AuthStoreError(f"custom role {role_id!r} not found")
        new_name = name if name is not None else existing.name
        new_permissions = (
            permissions if permissions is not None else existing.permissions
        )
        now = _now()
        try:
            self._connection.execute(
                "UPDATE auth_custom_roles SET name = ?, permissions_json = ?, "
                "updated_at = ? WHERE role_id = ?",
                (new_name, json.dumps(list(new_permissions)), now, role_id),
            )
        except sqlite3.IntegrityError as error:
            raise RbacConflictError(
                f"custom role name {new_name!r} already exists in scope"
            ) from error
        except sqlite3.Error as error:
            raise AuthStoreError("could not update custom role") from error
        role = self.get_custom_role(role_id)
        assert role is not None
        return role

    def delete_custom_role(self, role_id: str) -> bool:
        try:
            cursor = self._connection.execute(
                "DELETE FROM auth_custom_roles WHERE role_id = ?",
                (role_id,),
            )
        except sqlite3.Error as error:
            raise AuthStoreError("could not delete custom role") from error
        return cursor.rowcount > 0

    def assign_custom_role(
        self, role_id: str, principal_id: str
    ) -> tuple[CustomRoleAssignment, bool]:
        role = self.get_custom_role(role_id)
        if role is None:
            raise AuthStoreError(f"custom role {role_id!r} not found")
        if self.get_user(principal_id) is None:
            raise UserNotFoundError(f"user {principal_id!r} not found")
        existing = self._connection.execute(
            "SELECT role_id, principal_id, scope_kind, workspace_id, assigned_at "
            "FROM auth_custom_role_assignments "
            "WHERE role_id = ? AND principal_id = ?",
            (role_id, principal_id),
        ).fetchone()
        if existing is not None:
            return (
                CustomRoleAssignment(
                    role_id=existing["role_id"],
                    principal_id=existing["principal_id"],
                    scope_kind=existing["scope_kind"],
                    workspace_id=existing["workspace_id"],
                    assigned_at=existing["assigned_at"],
                ),
                False,
            )
        now = _now()
        scope_key = "" if role.scope_kind == "system" else role.workspace_id or ""
        try:
            self._connection.execute(
                "INSERT INTO auth_custom_role_assignments ("
                "role_id, principal_id, scope_kind, workspace_id, scope_key, "
                "assigned_at"
                ") VALUES (?, ?, ?, ?, ?, ?)",
                (
                    role_id,
                    principal_id,
                    role.scope_kind,
                    role.workspace_id,
                    scope_key,
                    now,
                ),
            )
        except sqlite3.Error as error:
            raise AuthStoreError("could not assign custom role") from error
        return (
            CustomRoleAssignment(
                role_id=role_id,
                principal_id=principal_id,
                scope_kind=role.scope_kind,
                workspace_id=role.workspace_id,
                assigned_at=now,
            ),
            True,
        )

    def unassign_custom_role(self, role_id: str, principal_id: str) -> bool:
        try:
            cursor = self._connection.execute(
                "DELETE FROM auth_custom_role_assignments "
                "WHERE role_id = ? AND principal_id = ?",
                (role_id, principal_id),
            )
        except sqlite3.Error as error:
            raise AuthStoreError("could not unassign custom role") from error
        return cursor.rowcount > 0

    def grant_permission(
        self,
        principal_id: str,
        permission: str,
        scope: AssignmentScope,
    ) -> tuple[PermissionGrant, bool]:
        if self.get_user(principal_id) is None:
            raise UserNotFoundError(f"user {principal_id!r} not found")
        kind, workspace_id, scope_key = _scope_parts(scope)
        existing = self._connection.execute(
            "SELECT principal_id, permission, scope_kind, workspace_id, "
            "granted_at FROM auth_permission_grants "
            "WHERE principal_id = ? AND permission = ? AND scope_kind = ? "
            "AND scope_key = ?",
            (principal_id, permission, kind, scope_key),
        ).fetchone()
        if existing is not None:
            return (
                PermissionGrant(
                    principal_id=existing["principal_id"],
                    permission=existing["permission"],
                    scope_kind=existing["scope_kind"],
                    workspace_id=existing["workspace_id"],
                    granted_at=existing["granted_at"],
                ),
                False,
            )
        now = _now()
        try:
            self._connection.execute(
                "INSERT INTO auth_permission_grants ("
                "principal_id, permission, scope_kind, workspace_id, scope_key, "
                "granted_at"
                ") VALUES (?, ?, ?, ?, ?, ?)",
                (principal_id, permission, kind, workspace_id, scope_key, now),
            )
        except sqlite3.Error as error:
            raise AuthStoreError("could not grant permission") from error
        return (
            PermissionGrant(
                principal_id=principal_id,
                permission=permission,
                scope_kind=kind,  # type: ignore[arg-type]
                workspace_id=workspace_id,
                granted_at=now,
            ),
            True,
        )

    def revoke_permission(
        self,
        principal_id: str,
        permission: str,
        scope: AssignmentScope,
    ) -> bool:
        kind, _, scope_key = _scope_parts(scope)
        try:
            cursor = self._connection.execute(
                "DELETE FROM auth_permission_grants "
                "WHERE principal_id = ? AND permission = ? AND scope_kind = ? "
                "AND scope_key = ?",
                (principal_id, permission, kind, scope_key),
            )
        except sqlite3.Error as error:
            raise AuthStoreError("could not revoke permission") from error
        return cursor.rowcount > 0

    def append_audit(
        self,
        *,
        actor_principal_id: str,
        action: str,
        resource_type: str,
        resource_id: str,
        target_principal_id: str | None,
        scope: AssignmentScope,
        snapshot_json: str,
    ) -> RbacAuditEvent:
        event_id = new_rbac_audit_event_id()
        occurred_at = _now()
        try:
            self._connection.execute(
                "INSERT INTO auth_rbac_audit ("
                "event_id, occurred_at, actor_principal_id, action, "
                "resource_type, resource_id, target_principal_id, scope_kind, "
                "workspace_id, snapshot_json"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event_id,
                    occurred_at,
                    actor_principal_id,
                    action,
                    resource_type,
                    resource_id,
                    target_principal_id,
                    scope.kind,
                    scope.workspace_id,
                    snapshot_json,
                ),
            )
        except sqlite3.Error as error:
            raise AuthStoreError("could not append rbac audit") from error
        return RbacAuditEvent(
            event_id=event_id,
            occurred_at=occurred_at,
            actor_principal_id=actor_principal_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            target_principal_id=target_principal_id,
            scope_kind=scope.kind,
            workspace_id=scope.workspace_id,
            snapshot_json=snapshot_json,
        )

    def list_audit_events(self, *, limit: int = 100) -> tuple[RbacAuditEvent, ...]:
        rows = self._connection.execute(
            "SELECT event_id, occurred_at, actor_principal_id, action, "
            "resource_type, resource_id, target_principal_id, scope_kind, "
            "workspace_id, snapshot_json "
            "FROM auth_rbac_audit ORDER BY occurred_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return tuple(
            RbacAuditEvent(
                event_id=row["event_id"],
                occurred_at=row["occurred_at"],
                actor_principal_id=row["actor_principal_id"],
                action=row["action"],
                resource_type=row["resource_type"],
                resource_id=row["resource_id"],
                target_principal_id=row["target_principal_id"],
                scope_kind=row["scope_kind"],
                workspace_id=row["workspace_id"],
                snapshot_json=row["snapshot_json"],
            )
            for row in rows
        )

    def _assignment_scope(
        self, scope_kind: str, workspace_id: str | None
    ) -> AssignmentScope:
        if scope_kind == "system":
            return AssignmentScope.system()
        assert workspace_id
        return AssignmentScope.workspace(workspace_id)

    def _role_from_row(self, row: sqlite3.Row) -> CustomRole:
        return CustomRole(
            role_id=row["role_id"],
            name=row["name"],
            scope_kind=row["scope_kind"],
            workspace_id=row["workspace_id"],
            permissions=tuple(json.loads(row["permissions_json"])),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _fetch_system_role(self, user_id: str):
        from domain.auth.models import SystemRole

        row = self._connection.execute(
            "SELECT user_id, role, status, granted_at "
            "FROM auth_system_roles WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row is None:
            return None
        return SystemRole(
            user_id=row["user_id"],
            role=row["role"],
            status=row["status"],
            granted_at=row["granted_at"],
        )

    def _list_memberships(self, principal_id: str) -> tuple[WorkspaceMembership, ...]:
        rows = self._connection.execute(
            "SELECT principal_id, workspace_id, role, status "
            "FROM auth_workspace_memberships WHERE principal_id = ?",
            (principal_id,),
        ).fetchall()
        return tuple(
            WorkspaceMembership(
                principal_id=row["principal_id"],
                workspace_id=row["workspace_id"],
                role=row["role"],
                status=row["status"],
            )
            for row in rows
        )
