"""Ports for local auth persistence (#182, #446)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol

from domain.auth.audit import AuditEvent
from domain.auth.models import (
    LoginAttemptState,
    ProjectGrant,
    StoredPreferences,
    StoredSession,
    StoredUser,
    SystemRole,
    WorkspaceMembership,
    WorkspaceRecord,
)
from domain.auth.principal import Principal
from domain.auth.workspace_lifecycle_audit import WorkspaceLifecycleAuditEvent

ClaimLoginResult = LoginAttemptState | Literal["locked"]


class WorkspaceRegistry(Protocol):
    """Persistence for the workspace directory (#457, #583)."""

    def list_workspaces(self) -> tuple[WorkspaceRecord, ...]:
        """Return every workspace directory row."""
        ...

    def get_workspace(self, workspace_id: str) -> WorkspaceRecord | None:
        """Return one workspace row, or ``None`` when absent."""
        ...

    def create_workspace(
        self,
        workspace_id: str,
        name: str,
        *,
        created_by_user_id: str,
    ) -> WorkspaceRecord:
        """Insert workspace + default scheme + succeeded lifecycle audit."""
        ...

    def append_workspace_lifecycle_audit(
        self, event: WorkspaceLifecycleAuditEvent
    ) -> None:
        """Append one lifecycle audit row (denied/invalid best-effort path)."""
        ...


class MembershipStore(Protocol):
    """Persistence for principal-to-workspace membership (#446)."""

    def grant_membership(
        self, principal_id: str, workspace_id: str, *, role: str = "member"
    ) -> WorkspaceMembership:
        """Ensure an active membership. Default role remains ``member`` (#446)."""
        ...

    def set_membership_role(
        self, principal_id: str, workspace_id: str, role: str
    ) -> WorkspaceMembership:
        """Set the membership role for an existing row (active or not)."""
        ...

    def get_membership(
        self, principal_id: str, workspace_id: str
    ) -> WorkspaceMembership | None:
        """Return the membership row, or ``None`` when absent."""
        ...

    def list_memberships(self, principal_id: str) -> tuple[WorkspaceMembership, ...]:
        """Return every membership for *principal_id*."""
        ...

    def disable_membership(self, principal_id: str, workspace_id: str) -> bool:
        """Mark membership disabled. Return whether a row was updated."""
        ...

    def revoke_membership(self, principal_id: str, workspace_id: str) -> bool:
        """Mark membership revoked. Return whether a row was updated."""
        ...


class ProjectGrantStore(Protocol):
    """Persistence for explicit project grants (#446).

    Grants are keyed by ``(principal_id, workspace_id, project_id)``. An active
    workspace membership is required before a grant may be written.
    """

    def grant_project(
        self, principal_id: str, workspace_id: str, project_id: str
    ) -> ProjectGrant:
        """Ensure an active project grant under an active membership."""
        ...

    def list_project_grants(
        self, principal_id: str, workspace_id: str
    ) -> tuple[ProjectGrant, ...]:
        """Return project grants for one principal in one workspace."""
        ...

    def revoke_project_grant(
        self, principal_id: str, workspace_id: str, project_id: str
    ) -> bool:
        """Mark the grant revoked. Return whether a row was updated."""
        ...


class SystemRoleStore(Protocol):
    """Persistence for system-scoped roles (#456)."""

    def grant_system_admin(self, user_id: str) -> SystemRole:
        """Ensure an active ``system_admin`` row for *user_id*."""
        ...

    def get_system_role(self, user_id: str) -> SystemRole | None: ...

    def list_system_roles(self, user_id: str) -> tuple[SystemRole, ...]: ...

    def count_enabled_system_admins(self) -> int:
        """Count active ``system_admin`` rows whose user account is active."""
        ...

    def revoke_system_admin(self, user_id: str) -> bool:
        """Remove the system role. Fails if it would leave zero enabled admins."""
        ...

    def disable_system_admin(self, user_id: str) -> bool:
        """Mark the system role disabled. Fails if last enabled admin."""
        ...


class AuthStore(Protocol):
    """Persistence for local users, sessions, preferences, and lockouts."""

    def create_user(self, username: str, password: str) -> StoredUser: ...

    def get_user_by_username(self, username: str) -> StoredUser | None: ...

    def get_user(self, user_id: str) -> StoredUser | None: ...

    def list_users(self) -> tuple[StoredUser, ...]:
        """Return all users ordered by username (case-insensitive)."""
        ...

    def disable_user(self, user_id: str) -> bool:
        """Mark the user disabled. Fails if last enabled system admin."""
        ...

    def disable_user_and_revoke_sessions(self, user_id: str) -> bool:
        """Disable user and revoke all sessions in one AuthStore transaction (#454).

        Last-admin check runs inside the same transaction. Idempotent when already
        disabled. Fails if last enabled system admin.
        """
        ...

    def enable_user(self, user_id: str) -> bool:
        """Mark a disabled user active again. Does not restore sessions (#454)."""
        ...

    def set_password_and_revoke_sessions(self, user_id: str, password: str) -> bool:
        """Apply shared password policy, update hash, revoke sessions atomically (#454)."""
        ...

    def delete_user(self, user_id: str) -> bool:
        """Delete the user and related auth rows. Fails if last enabled admin."""
        ...

    def authenticate(self, username: str, password: str) -> Principal | None: ...

    def create_session(
        self,
        user_id: str,
        *,
        ttl_seconds: int,
        now: datetime | None = None,
    ) -> tuple[str, StoredSession]: ...

    def get_session(
        self,
        session_id: str,
        *,
        now: datetime | None = None,
    ) -> StoredSession | None: ...

    def revoke_session(
        self, session_id: str, *, now: datetime | None = None
    ) -> bool: ...

    def get_preferences(self, user_id: str) -> StoredPreferences | None: ...

    def put_preferences(
        self,
        user_id: str,
        *,
        provider: str | None,
        model: str | None,
    ) -> StoredPreferences: ...

    def claim_login_attempt(
        self,
        username: str,
        *,
        max_failures: int,
        lockout_seconds: int,
        now: datetime | None = None,
    ) -> ClaimLoginResult:
        """Atomically check lockout and reserve a failure slot before verify."""
        ...

    def clear_login_attempts(self, username: str) -> None: ...

    def is_locked(
        self, username: str, *, now: datetime | None = None
    ) -> bool: ...


class LocalAuthStore(
    AuthStore, MembershipStore, ProjectGrantStore, SystemRoleStore, Protocol
):
    """SQL-backed auth facade: users/sessions, membership, grants, system roles."""


class AuditEventStore(Protocol):
    """Append-only workspace security audit persistence (#450).

    Orthogonal to RBAC mutation audit (``RbacAuditEvent`` / ``auth_rbac_audit``).
    Listing is always workspace-scoped — there is no cross-workspace list API.
    """

    def append(self, event: AuditEvent) -> None:
        """Persist one closed-field audit event."""
        ...

    def list_for_workspace(
        self, workspace_id: str, *, limit: int = 50
    ) -> tuple[AuditEvent, ...]:
        """Return newest-first events for *workspace_id* only.

        Ordering: ``occurred_at DESC``, then insertion order DESC.
        """
        ...


# RBAC unit-of-work port lives in ``domain.auth.rbac_uow.RbacUnitOfWork`` (#538).
# SqlAuthStore.rbac_unit_of_work() opens BEGIN IMMEDIATE for authorize-and-mutate.
# SqlAuthStore.rbac_read_session() loads assignments without the write lock.
