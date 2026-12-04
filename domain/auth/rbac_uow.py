"""RBAC unit-of-work port for atomic authorize-and-mutate (#538)."""

from __future__ import annotations

from typing import Protocol

from domain.auth.authorization import AssignmentScope, RoleAssignments
from domain.auth.models import (
    CustomRole,
    CustomRoleAssignment,
    PermissionGrant,
    RbacAuditEvent,
    StoredUser,
    WorkspaceMembership,
)


class RbacUnitOfWork(Protocol):
    """Single-transaction seam for RBAC reads, guards inputs, writes, audit."""

    def load_assignments(self, user_id: str) -> RoleAssignments:
        """Load fixed roles, active custom roles, and direct grants."""
        ...

    def get_user(self, user_id: str) -> StoredUser | None: ...

    def get_membership(
        self, principal_id: str, workspace_id: str
    ) -> WorkspaceMembership | None: ...

    def get_custom_role(self, role_id: str) -> CustomRole | None: ...

    def list_custom_roles(self, scope: AssignmentScope) -> tuple[CustomRole, ...]: ...

    def count_role_assignments(self, role_id: str) -> int: ...

    def list_role_assignment_principals(
        self, role_id: str
    ) -> tuple[tuple[str, str, str], ...]:
        """Return (principal_id, username, assigned_at) for a role."""
        ...

    def create_custom_role(
        self,
        *,
        name: str,
        scope: AssignmentScope,
        permissions: tuple[str, ...],
    ) -> CustomRole:
        """Insert a new custom role. Raises on duplicate name in scope."""
        ...

    def update_custom_role(
        self,
        role_id: str,
        *,
        name: str | None,
        permissions: tuple[str, ...] | None,
    ) -> CustomRole:
        """Update mutable fields. Role id and scope are immutable."""
        ...

    def delete_custom_role(self, role_id: str) -> bool:
        """Delete role when unassigned. Return whether a row was removed."""
        ...

    def assign_custom_role(
        self, role_id: str, principal_id: str
    ) -> tuple[CustomRoleAssignment, bool]:
        """Assign role. Second value is True when a new row was created."""
        ...

    def unassign_custom_role(self, role_id: str, principal_id: str) -> bool:
        """Remove assignment. Return whether a row was removed."""
        ...

    def grant_permission(
        self,
        principal_id: str,
        permission: str,
        scope: AssignmentScope,
    ) -> tuple[PermissionGrant, bool]:
        """Grant permission. Second value is True when a new row was created."""
        ...

    def revoke_permission(
        self,
        principal_id: str,
        permission: str,
        scope: AssignmentScope,
    ) -> bool:
        """Revoke permission. Return whether a row was removed."""
        ...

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
        """Append one audit event for a successful state transition."""
        ...

    def list_audit_events(self, *, limit: int = 100) -> tuple[RbacAuditEvent, ...]:
        """Return recent audit events (newest first)."""
        ...
