"""Presentation bridge for workspace audit emission (#450)."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from application.auth.audit_emit import record_workspace_audit
from composition.auth import build_audit_event_store
from domain.auth.audit import AuditAction, AuditOutcome, AuditResourceKind
from domain.project.access import ProjectAccessCaller
from infrastructure.config import Settings


def emit_workspace_audit(
    settings: Settings,
    caller: ProjectAccessCaller,
    *,
    action: AuditAction,
    resource_kind: AuditResourceKind,
    resource_id: str | None,
    outcome: AuditOutcome,
    resource_in_trusted_workspace: bool = False,
) -> None:
    """Emit a trusted-workspace audit event for the authenticated caller."""
    record_workspace_audit(
        build_audit_event_store(settings),
        actor_user_id=caller.principal.user_id,
        workspace_id=caller.workspace_id,
        action=action,
        resource_kind=resource_kind,
        resource_id=resource_id,
        outcome=outcome,
        resource_in_trusted_workspace=resource_in_trusted_workspace,
    )


def oauth_hub_result(url: str, *, param: str) -> str | None:
    """Return the non-sensitive Hub OAuth result query value, if present."""
    values = parse_qs(urlparse(url).query).get(param)
    if not values:
        return None
    return values[0]


def emit_oauth_callback_audit(
    settings: Settings,
    caller: ProjectAccessCaller,
    *,
    connector_id: str,
    hub_param: str,
    redirect_url: str,
) -> None:
    """Emit callback audit for known outcomes; skip invalid/replayed state."""
    result = oauth_hub_result(redirect_url, param=hub_param)
    outcome: AuditOutcome | None
    if result == "connected":
        outcome = "allowed"
    elif result == "denied":
        outcome = "denied"
    elif result == "error":
        outcome = "error"
    else:
        return
    emit_workspace_audit(
        settings,
        caller,
        action="connector.oauth.callback",
        resource_kind="connector",
        resource_id=connector_id,
        outcome=outcome,
        resource_in_trusted_workspace=True,
    )
