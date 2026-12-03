"""Safe workspace audit emission (#450).

Append failures never change the caller outcome. Denied probes never store a
foreign ``resource_id``. Events require a trusted workspace id.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timezone

from domain.auth.audit import (
    AuditAction,
    AuditOutcome,
    AuditResourceKind,
    make_audit_event,
)
from domain.auth.ports import AuditEventStore

_LOG = logging.getLogger(__name__)


def record_workspace_audit(
    store: AuditEventStore | Callable[[], AuditEventStore],
    *,
    actor_user_id: str,
    workspace_id: str | None,
    action: AuditAction,
    resource_kind: AuditResourceKind,
    resource_id: str | None,
    outcome: AuditOutcome,
    resource_in_trusted_workspace: bool = False,
    occurred_at: str | None = None,
) -> None:
    """Append a closed-field audit event; never raise to the caller.

    Args:
        store: Audit event store port, or a zero-arg factory that returns one.
            Factory construction runs inside the never-raise guard so store
            wiring failures cannot change the caller outcome.
        actor_user_id: Authenticated principal id.
        workspace_id: Trusted workspace id, or ``None`` to skip emission.
        action: Closed audit action.
        resource_kind: Closed resource kind.
        resource_id: Opaque resource id; stripped on denied foreign probes.
        outcome: ``allowed`` / ``denied`` / ``error``.
        resource_in_trusted_workspace: When False and outcome is denied, force
            ``resource_id=None`` so probed foreign ids are never stored.
        occurred_at: ISO-8601 timestamp; defaults to UTC now.
    """
    if workspace_id is None or not str(workspace_id).strip():
        return
    safe_resource_id = resource_id
    if outcome == "denied" and not resource_in_trusted_workspace:
        safe_resource_id = None
    stamp = occurred_at or datetime.now(timezone.utc).isoformat()
    try:
        event = make_audit_event(
            actor_user_id=actor_user_id,
            workspace_id=workspace_id,
            action=action,
            resource_kind=resource_kind,
            resource_id=safe_resource_id,
            outcome=outcome,
            occurred_at=stamp,
        )
        # Factories have no ``append``; concrete stores do. Resolve inside the
        # guard so ``build_audit_event_store`` failures cannot escape.
        resolved = store if hasattr(store, "append") else store()
        resolved.append(event)  # type: ignore[union-attr]
    except Exception:
        _LOG.warning("audit append failed for action=%s", action)
