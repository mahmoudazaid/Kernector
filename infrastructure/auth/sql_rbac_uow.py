"""SQLite RBAC unit-of-work session (#538 / #563)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from domain.auth.authorization import (
    AssignmentScope,
    DirectGrantHolding,
    PermissionScheme,
    RoleAssignments,
    SchemeBinding,
)
from domain.auth.models import (
    PermissionGrant,
    RbacAuditEvent,
    StoredUser,
    SYSTEM_ADMIN_ROLE,
    WorkspaceMembership,
)
from domain.auth.rbac_ids import new_rbac_audit_event_id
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

        workspace_schemes = self._load_workspace_schemes(active_workspaces)
        return RoleAssignments(
            system_roles=tuple(system_roles),
            workspace_roles=workspace_roles,  # type: ignore[arg-type]
            workspace_schemes=workspace_schemes,
            direct_grants=tuple(direct_grants),
        )

    def _load_workspace_schemes(
        self, active_workspaces: set[str]
    ) -> dict[str, PermissionScheme]:
        """Load persisted active schemes for memberships (fail-closed if missing)."""
        if not active_workspaces:
            return {}
        placeholders = ",".join("?" for _ in active_workspaces)
        active_rows = self._connection.execute(
            f"SELECT workspace_id, scheme_id FROM auth_workspace_active_schemes "
            f"WHERE workspace_id IN ({placeholders})",
            tuple(active_workspaces),
        ).fetchall()
        if not active_rows:
            return {}
        schemes = self._schemes_by_ids({row["scheme_id"] for row in active_rows})
        result: dict[str, PermissionScheme] = {}
        for row in active_rows:
            scheme = schemes.get(row["scheme_id"])
            if scheme is not None:
                result[row["workspace_id"]] = scheme
        return result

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

    def get_permission_scheme(self, scheme_id: str) -> PermissionScheme | None:
        return self._schemes_by_ids({scheme_id}).get(scheme_id)

    def list_permission_schemes(self) -> tuple[PermissionScheme, ...]:
        rows = self._connection.execute(
            "SELECT scheme_id FROM auth_permission_schemes ORDER BY name"
        ).fetchall()
        scheme_ids = {row["scheme_id"] for row in rows}
        schemes = self._schemes_by_ids(scheme_ids)
        return tuple(
            schemes[row["scheme_id"]]
            for row in rows
            if row["scheme_id"] in schemes
        )

    def get_workspace_active_scheme(
        self, workspace_id: str
    ) -> PermissionScheme | None:
        return self._load_workspace_schemes({workspace_id}).get(workspace_id)

    def _schemes_by_ids(
        self, scheme_ids: set[str]
    ) -> dict[str, PermissionScheme]:
        if not scheme_ids:
            return {}
        scheme_placeholders = ",".join("?" for _ in scheme_ids)
        scheme_meta: dict[str, str] = {}
        for row in self._connection.execute(
            f"SELECT scheme_id, name FROM auth_permission_schemes "
            f"WHERE scheme_id IN ({scheme_placeholders})",
            tuple(scheme_ids),
        ).fetchall():
            scheme_meta[row["scheme_id"]] = row["name"]
        if not scheme_meta:
            return {}

        bindings_by_scheme: dict[str, dict[str, list[str]]] = {
            scheme_id: {} for scheme_id in scheme_meta
        }
        for row in self._connection.execute(
            f"SELECT scheme_id, role_key, permission "
            f"FROM auth_permission_scheme_bindings "
            f"WHERE scheme_id IN ({scheme_placeholders}) "
            f"ORDER BY scheme_id, role_key, permission",
            tuple(scheme_meta),
        ).fetchall():
            by_role = bindings_by_scheme.setdefault(row["scheme_id"], {})
            by_role.setdefault(row["role_key"], []).append(row["permission"])

        return {
            scheme_id: PermissionScheme(
                scheme_id=scheme_id,
                name=name,
                bindings=tuple(
                    SchemeBinding(
                        role_key=role_key,  # type: ignore[arg-type]
                        permissions=tuple(permissions),  # type: ignore[arg-type]
                    )
                    for role_key, permissions in sorted(
                        bindings_by_scheme.get(scheme_id, {}).items()
                    )
                ),
            )
            for scheme_id, name in scheme_meta.items()
        }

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
