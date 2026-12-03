"""Closed-field append-only workspace audit events (#450).

Orthogonal to RBAC mutation audit (``RbacAuditEvent`` / ``auth_rbac_audit``).
Safety comes from the closed field set — there is no free-form payload.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal, get_args

MAX_AUDIT_RESOURCE_ID_LEN = 128

AuditAction = Literal[
    "authz.deny",
    "connector.oauth.start",
    "connector.oauth.callback",
    "connector.oauth.refresh",
    "connector.disconnect",
    "connector.pat.submit",
    "connector.site.select",
    "connector.project.select",
    "retrieval.deny",
    "catalog.deny",
    "chat.deny",
    "project.deny",
    "mcp.deny",
    # Reserved for #457 (authenticated membership admin HTTP).
    "membership.grant",
    "membership.revoke",
    "membership.disable",
]

AuditResourceKind = Literal[
    "workspace",
    "project",
    "document",
    "connector",
    "oauth_state",
    "membership",
    "chat",
    "mcp_tool",
]

AuditOutcome = Literal["allowed", "denied", "error"]

_AUDIT_ACTIONS = frozenset(get_args(AuditAction))
_AUDIT_RESOURCE_KINDS = frozenset(get_args(AuditResourceKind))
_AUDIT_OUTCOMES = frozenset(get_args(AuditOutcome))


class AuditEventError(ValueError):
    """Invalid closed-field audit event input."""


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """Append-only workspace security audit row (#450)."""

    event_id: str
    actor_user_id: str
    workspace_id: str
    action: AuditAction
    resource_kind: AuditResourceKind
    resource_id: str | None
    outcome: AuditOutcome
    occurred_at: str


def new_audit_event_id() -> str:
    """Opaque id distinct from RBAC ``aud_`` prefixes."""
    return f"waud_{uuid.uuid4().hex}"


def make_audit_event(
    *,
    actor_user_id: str,
    workspace_id: str,
    action: AuditAction,
    resource_kind: AuditResourceKind,
    resource_id: str | None,
    outcome: AuditOutcome,
    occurred_at: str,
    event_id: str | None = None,
) -> AuditEvent:
    """Build an ``AuditEvent``, rejecting unknown or empty closed fields."""
    if not actor_user_id or not actor_user_id.strip():
        raise AuditEventError("actor_user_id must be non-empty")
    if not workspace_id or not workspace_id.strip():
        raise AuditEventError("workspace_id must be non-empty")
    if action not in _AUDIT_ACTIONS:
        raise AuditEventError(f"unknown action: {action!r}")
    if resource_kind not in _AUDIT_RESOURCE_KINDS:
        raise AuditEventError(f"unknown resource_kind: {resource_kind!r}")
    if outcome not in _AUDIT_OUTCOMES:
        raise AuditEventError(f"unknown outcome: {outcome!r}")
    if not occurred_at or not occurred_at.strip():
        raise AuditEventError("occurred_at must be non-empty")
    if resource_id is not None:
        if not resource_id.strip():
            raise AuditEventError("resource_id must be non-empty when provided")
        if len(resource_id) > MAX_AUDIT_RESOURCE_ID_LEN:
            raise AuditEventError(
                f"resource_id exceeds {MAX_AUDIT_RESOURCE_ID_LEN} characters"
            )
    return AuditEvent(
        event_id=event_id or new_audit_event_id(),
        actor_user_id=actor_user_id,
        workspace_id=workspace_id,
        action=action,
        resource_kind=resource_kind,
        resource_id=resource_id,
        outcome=outcome,
        occurred_at=occurred_at,
    )
