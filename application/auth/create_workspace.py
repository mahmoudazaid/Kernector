"""Create workspace application use case (#583)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from domain.auth.models import WorkspaceRecord
from domain.auth.workspace_lifecycle_audit import (
    WorkspaceLifecycleAuditEvent,
    new_workspace_lifecycle_event_id,
)
from domain.auth.workspace_validation import (
    WorkspaceValidationError,
    accepted_workspace_id,
    validate_new_workspace,
)
from infrastructure.auth.errors import DuplicateWorkspaceError

_LOG = logging.getLogger(__name__)


class WorkspaceCreateDeniedError(PermissionError):
    """Actor lacks ``system.workspaces.create``."""


class _CreateWorkspaceStore(Protocol):
    def create_workspace(
        self,
        workspace_id: str,
        name: str,
        *,
        created_by_user_id: str,
    ) -> WorkspaceRecord: ...

    def append_workspace_lifecycle_audit(
        self, event: WorkspaceLifecycleAuditEvent
    ) -> None: ...


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class CreateWorkspace:
    """Authorize, validate, persist, and audit workspace creation."""

    store: _CreateWorkspaceStore
    may_create: Callable[[str], bool]

    def execute(
        self,
        *,
        actor_user_id: str,
        workspace_id: str,
        name: str,
    ) -> WorkspaceRecord:
        """Create a workspace for *actor_user_id*.

        Authorization runs before validation so unauthorized malformed requests
        audit as ``denied`` with ``workspace_id=None``. Audit never stores raw
        invalid id payloads — only slug-validated ids.
        """
        if not self.may_create(actor_user_id):
            self._best_effort_audit(
                actor_user_id=actor_user_id,
                workspace_id=None,
                outcome="denied",
                detail_code="forbidden",
            )
            raise WorkspaceCreateDeniedError(
                "missing permission system.workspaces.create"
            )

        try:
            validated = validate_new_workspace(workspace_id, name)
        except WorkspaceValidationError:
            accepted = accepted_workspace_id(workspace_id)
            detail_code = (
                "invalid_name"
                if accepted is not None
                else "invalid_workspace_id"
            )
            self._best_effort_audit(
                actor_user_id=actor_user_id,
                workspace_id=accepted,
                outcome="invalid",
                detail_code=detail_code,
            )
            raise

        try:
            return self.store.create_workspace(
                validated.workspace_id,
                validated.name,
                created_by_user_id=actor_user_id,
            )
        except DuplicateWorkspaceError:
            self._best_effort_audit(
                actor_user_id=actor_user_id,
                workspace_id=validated.workspace_id,
                outcome="invalid",
                detail_code="workspace_id_taken",
            )
            raise

    def _best_effort_audit(
        self,
        *,
        actor_user_id: str,
        workspace_id: str | None,
        outcome: str,
        detail_code: str,
    ) -> None:
        event = WorkspaceLifecycleAuditEvent(
            event_id=new_workspace_lifecycle_event_id(),
            occurred_at=_now(),
            actor_user_id=actor_user_id,
            action="workspace.create",
            workspace_id=workspace_id,
            outcome=outcome,  # type: ignore[arg-type]
            detail_code=detail_code,
        )
        try:
            self.store.append_workspace_lifecycle_audit(event)
        except Exception:
            _LOG.exception(
                "workspace lifecycle audit append failed action=%s outcome=%s",
                event.action,
                event.outcome,
            )
