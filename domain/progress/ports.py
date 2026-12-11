"""Ports for the shared operation progress ledger (ADR 0019 §1, §7, §10, §12)."""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Protocol

from domain.progress.models import (
    OperationCounts,
    OperationOwner,
    OperationReader,
    OperationSnapshot,
    OperationStatus,
)


@dataclass(frozen=True, slots=True)
class Registered:
    """Registration succeeded.

    Attributes:
        update_token (str): Opaque internal token required on every mutating
            store call. Never returned through an API or written to logs.
    """

    update_token: str

    def __repr__(self) -> str:
        return "Registered(update_token='***')"


class RegistrationRejection(enum.StrEnum):
    """Why a registration was refused (the business call still runs)."""

    DUPLICATE = "duplicate"
    CAPACITY = "capacity"


@dataclass(frozen=True, slots=True)
class Rejected:
    """Registration refused; the operation runs untracked."""

    reason: RegistrationRejection


RegistrationResult = Registered | Rejected


class OperationProgressStore(Protocol):
    """Workspace-keyed progress ledger.

    Implementations must provide atomic create-if-absent, token-gated updates,
    terminal immutability, a monotonic ``sequence``, retention, stale-running
    abandonment, workspace-local eviction, and a record cap. The shared
    contract suite in ``test/infrastructure/progress/store_contract.py`` is the
    executable definition.
    """

    def register(
        self,
        owner: OperationOwner,
        *,
        operation_id: str,
        kind: str,
        subject: str | None,
    ) -> RegistrationResult:
        """Create a running record if ``(workspace, operation_id)`` is absent."""
        ...

    def update(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        update_token: str,
        stage: str | None = None,
        counts: OperationCounts | None = None,
    ) -> bool:
        """Apply a heartbeat/stage/count update to a running record."""
        ...

    def finish(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        update_token: str,
        status: OperationStatus,
        stage: str | None = None,
        error_code: str | None = None,
    ) -> bool:
        """Move a running record to a terminal status."""
        ...

    def get(self, workspace_id: str, operation_id: str) -> OperationSnapshot | None:
        """Return the readable record for this workspace, if any."""
        ...


class ProgressReporter(Protocol):
    """What pipelines may do with the active operation (never start one)."""

    def report_stage(
        self,
        stage: str,
        *,
        processed: int | None = None,
        total: int | None = None,
    ) -> None:
        """Report entering *stage*, optionally with item counts."""
        ...

    def mark_awaiting_input(self) -> None:
        """End the active operation as ``awaiting_input`` (HITL pause)."""
        ...

    def mark_cancelled(self, *, error_code: str) -> None:
        """End the active operation as ``cancelled`` with a safe code."""
        ...


class OperationReadPolicy(Protocol):
    """Decides whether a member of the workspace may read one record."""

    def can_read(self, reader: OperationReader, snapshot: OperationSnapshot) -> bool:
        """Return whether *reader* may read *snapshot*."""
        ...


class ProgressVocabulary(Protocol):
    """Registered kinds and their stages (composition-supplied)."""

    def has_kind(self, kind: str) -> bool:
        """Return whether *kind* is registered."""
        ...

    def allows(self, kind: str, stage: str) -> bool:
        """Return whether *stage* is registered for *kind*."""
        ...
