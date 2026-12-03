"""Workspace audit event list HTTP (#450)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field

from composition.auth import build_audit_event_store, build_auth_store
from composition.auth.audit_permission import may_read_system_audit
from composition.auth.authorization import (
    build_authorization_policy,
    load_role_assignments,
)
from presentation.http.auth_session import with_no_store
from presentation.http.deps import (
    AuthenticatedSessionDep,
    TrustedCallerDep,
    get_settings,
)
from presentation.http.errors import problem_responses

router = APIRouter(prefix="/api/v1/workspace/audit", tags=["workspace-audit"])

_DEFAULT_LIMIT = 50
_MIN_LIMIT = 1
_MAX_LIMIT = 200


class AuditEventResponse(BaseModel):
    event_id: str
    actor_user_id: str
    workspace_id: str
    action: str
    resource_kind: str
    resource_id: str | None
    outcome: Literal["allowed", "denied", "error"]
    occurred_at: str


class AuditEventListResponse(BaseModel):
    events: list[AuditEventResponse] = Field(default_factory=list)


def _forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="Forbidden.")


def _require_audit_read(session) -> None:
    settings = get_settings()
    assignments = load_role_assignments(
        build_auth_store(settings), session.principal.user_id
    )
    if not may_read_system_audit(
        authz_policy=build_authorization_policy(),
        assignments=assignments,
    ):
        raise _forbidden()


def _clamp_limit(limit: int) -> int:
    if limit < _MIN_LIMIT:
        return _MIN_LIMIT
    if limit > _MAX_LIMIT:
        return _MAX_LIMIT
    return limit


@router.get(
    "/events",
    response_model=AuditEventListResponse,
    responses=problem_responses(401, 403, 500),
)
def list_workspace_audit_events(
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
    limit: int = Query(default=_DEFAULT_LIMIT),
) -> AuditEventListResponse:
    _require_audit_read(session)
    with_no_store(response)
    clamped = _clamp_limit(limit)
    try:
        events = build_audit_event_store(get_settings()).list_for_workspace(
            caller.workspace_id,
            limit=clamped,
        )
    except Exception as error:
        raise HTTPException(status_code=500, detail="Operational error.") from error
    return AuditEventListResponse(
        events=[
            AuditEventResponse(
                event_id=event.event_id,
                actor_user_id=event.actor_user_id,
                workspace_id=event.workspace_id,
                action=event.action,
                resource_kind=event.resource_kind,
                resource_id=event.resource_id,
                outcome=event.outcome,
                occurred_at=event.occurred_at,
            )
            for event in events
        ]
    )
