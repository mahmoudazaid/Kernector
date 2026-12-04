"""RBAC unit-of-work port for atomic authorize-and-mutate (#538 / #563)."""

from __future__ import annotations

from typing import Protocol

from domain.auth.authorization import AssignmentScope, PermissionScheme, RoleAssignments
from domain.auth.models import (
    PermissionGrant,
    RbacAuditEvent,
    StoredUser,
    WorkspaceMembership,
)


class RbacUnitOfWork(Protocol):
    """Single-transaction seam for RBAC reads, guards inputs, writes, audit."""

    def load_assignments(self, user_id: str) -> RoleAssignments:
        """Load fixed roles, active schemes, and direct grants."""
        ...

    def get_user(self, user_id: str) -> StoredUser | None: ...

    def get_membership(
        self, principal_id: str, workspace_id: str
    ) -> WorkspaceMembership | None: ...

    def get_permission_scheme(self, scheme_id: str) -> PermissionScheme | None:
        """Return one permission scheme with bindings, or None."""
        ...

    def list_permission_schemes(self) -> tuple[PermissionScheme, ...]:
        """Return all permission schemes (system catalog; no workspace ids)."""
        ...

    def get_workspace_active_scheme(
        self, workspace_id: str
    ) -> PermissionScheme | None:
        """Return the active scheme for *workspace_id*, or None if unmapped."""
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
