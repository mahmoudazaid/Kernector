"""Persisted auth record shapes (#182, #446, #457, #563)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

MembershipStatus = Literal["active", "disabled", "revoked"]
ProjectGrantStatus = Literal["active", "revoked"]
UserStatus = Literal["active", "disabled"]
SystemRoleStatus = Literal["active", "disabled"]
WorkspaceLifecycle = Literal["active", "archived"]
MEMBER_ROLE: Literal["member"] = "member"
SYSTEM_ADMIN_ROLE: Literal["system_admin"] = "system_admin"


@dataclass(frozen=True, slots=True)
class WorkspaceRecord:
    """Persisted workspace directory row (#457, #583).

    ``created_by_user_id`` is nullable for migrated legacy rows.
    """

    workspace_id: str
    name: str
    lifecycle: WorkspaceLifecycle
    created_by_user_id: str | None = None


@dataclass(frozen=True, slots=True)
class WorkspaceMembership:
    """Principal membership in one workspace.

    ``role`` is a workspace role string (``workspace_admin`` / ``member`` /
    ``viewer``). Permission evaluation is ADR 0016 / #456; #446 stores the
    value and project grants.
    """

    principal_id: str
    workspace_id: str
    role: str
    status: MembershipStatus


@dataclass(frozen=True, slots=True)
class ProjectGrant:
    """Explicit project access grant within a workspace membership (#446)."""

    principal_id: str
    workspace_id: str
    project_id: str
    status: ProjectGrantStatus


@dataclass(frozen=True, slots=True)
class SystemRole:
    """System-scoped role assignment (#456). Only ``system_admin`` is stored."""

    user_id: str
    role: str
    status: SystemRoleStatus
    granted_at: str


@dataclass(frozen=True, slots=True)
class StoredUser:
    """User row without a plaintext password."""

    user_id: str
    username: str
    password_hash: str
    created_at: str
    updated_at: str
    status: UserStatus = "active"


@dataclass(frozen=True, slots=True)
class StoredSession:
    """Session row keyed by hashed session id."""

    session_id_hash: str
    user_id: str
    expires_at: str
    created_at: str
    revoked_at: str | None = None
    selected_workspace_id: str | None = None


@dataclass(frozen=True, slots=True)
class StoredPreferences:
    """Per-user preferred provider/model."""

    user_id: str
    provider: str | None
    model: str | None
    updated_at: str


@dataclass(frozen=True, slots=True)
class LoginAttemptState:
    """Failed-login counter and optional lockout deadline."""

    username: str
    failure_count: int
    locked_until: str | None
    updated_at: str


RbacScopeKind = Literal["system", "workspace"]
RbacAuditAction = Literal[
    "permission.grant",
    "permission.revoke",
]


@dataclass(frozen=True, slots=True)
class PermissionGrant:
    """Direct permission grant to a principal (#538 / #563)."""

    principal_id: str
    permission: str
    scope_kind: RbacScopeKind
    workspace_id: str | None
    granted_at: str


@dataclass(frozen=True, slots=True)
class RbacAuditEvent:
    """Append-only RBAC mutation audit row (#538)."""

    event_id: str
    occurred_at: str
    actor_principal_id: str
    action: str
    resource_type: str
    resource_id: str
    target_principal_id: str | None
    scope_kind: RbacScopeKind
    workspace_id: str | None
    snapshot_json: str


# Workspace security audit (`AuditEvent`) lives in ``domain.auth.audit`` (#450).
# It is intentionally separate from ``RbacAuditEvent`` / ``auth_rbac_audit``.
