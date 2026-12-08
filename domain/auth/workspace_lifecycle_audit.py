"""Workspace lifecycle audit events for create/rename/archive (#583)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

WorkspaceLifecycleAction = Literal["workspace.create"]
WorkspaceLifecycleOutcome = Literal["succeeded", "denied", "invalid"]


@dataclass(frozen=True, slots=True)
class WorkspaceLifecycleAuditEvent:
    """Sanitized lifecycle audit row — no raw request payloads."""

    event_id: str
    occurred_at: str
    actor_user_id: str
    action: WorkspaceLifecycleAction
    workspace_id: str | None
    outcome: WorkspaceLifecycleOutcome
    detail_code: str | None


def new_workspace_lifecycle_event_id() -> str:
    """Return a unique lifecycle audit event id."""
    return f"wlaud_{uuid.uuid4().hex}"
