"""The only read path for operation progress (ADR 0019 §2, §7, §8)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from application.observability import log_operation
from application.progress.operation_ids import parse_operation_id
from domain.progress import (
    OperationCounts,
    OperationProgressStore,
    OperationReader,
    OperationReadPolicy,
    OperationSnapshot,
)

logger = logging.getLogger(__name__)

_OPERATION = "operation_progress"
_ACTIVE_MEMBERSHIP = "active"


class ProgressMembershipRequiredError(Exception):
    """The reader has no usable membership in the trusted workspace."""


class _Membership(Protocol):
    status: str


class MembershipReader(Protocol):
    """Current workspace membership lookup."""

    def get_membership(self, principal_id: str, workspace_id: str) -> _Membership | None:
        """Return the membership row, or ``None`` when absent."""
        ...


@dataclass(frozen=True, slots=True)
class OperationProgressView:
    """Presentation-safe progress. Never carries workspace, principal, or token."""

    operation_id: str
    kind: str
    stage: str | None
    subject: str | None
    status: str
    sequence: int
    counts: OperationCounts | None
    error_code: str | None
    started_at: datetime
    updated_at: datetime
    completed_at: datetime | None

    @classmethod
    def from_snapshot(cls, snapshot: OperationSnapshot) -> OperationProgressView:
        """Project a ledger snapshot onto the safe view."""
        return cls(
            operation_id=snapshot.operation_id,
            kind=snapshot.kind,
            stage=snapshot.stage,
            subject=snapshot.subject,
            status=snapshot.status.value,
            sequence=snapshot.sequence,
            counts=snapshot.counts,
            error_code=snapshot.error_code,
            started_at=snapshot.started_at,
            updated_at=snapshot.updated_at,
            completed_at=snapshot.completed_at,
        )


class CreatorOnlyReadPolicy:
    """Default policy: only the creating principal, in the same workspace."""

    def can_read(self, reader: OperationReader, snapshot: OperationSnapshot) -> bool:
        """Return whether *reader* created *snapshot* in its own workspace."""
        return (
            reader.workspace_id == snapshot.workspace_id
            and reader.principal_id == snapshot.principal_id
        )


class GetOperationProgress:
    """Read one operation for a trusted reader.

    Order: usable membership (every call, creators included), id validation
    without a lookup, lookup in the reader's workspace only, then the read
    policy. Misses, denials, and infrastructure errors all return ``None`` so
    callers cannot tell them apart.

    Args:
        store: The process's ``OperationProgressStore``.
        policy: Composition-selected ``OperationReadPolicy``.
        memberships: Current membership lookup.
    """

    def __init__(
        self,
        store: OperationProgressStore,
        policy: OperationReadPolicy,
        memberships: MembershipReader,
        *,
        membership_independent: Callable[[str], bool] | None = None,
    ) -> None:
        self._store = store
        self._policy = policy
        self._memberships = memberships
        self._membership_independent = membership_independent

    def execute(
        self, reader: OperationReader, operation_id: str
    ) -> OperationProgressView | None:
        """Return the view, or ``None`` when missing, denied, or unreadable.

        Raises:
            ProgressMembershipRequiredError: The reader has no active membership
                in its trusted workspace (unless membership-independent).
        """
        try:
            independent = (
                self._membership_independent is not None
                and self._membership_independent(reader.principal_id)
            )
        except Exception as error:  # noqa: BLE001 - reads fail closed
            return self._failed(error)
        if not independent:
            try:
                membership = self._memberships.get_membership(
                    reader.principal_id, reader.workspace_id
                )
            except Exception as error:  # noqa: BLE001 - reads fail closed
                return self._failed(error)
            if (
                membership is None
                or getattr(membership, "status", None) != _ACTIVE_MEMBERSHIP
            ):
                raise ProgressMembershipRequiredError(
                    "workspace membership is required to read progress"
                )
        parsed = parse_operation_id(operation_id)
        if parsed is None:
            return self._miss()
        try:
            snapshot = self._store.get(reader.workspace_id, parsed)
            if snapshot is None or snapshot.workspace_id != reader.workspace_id:
                return self._miss()
            if not self._policy.can_read(reader, snapshot):
                return self._miss()
            return OperationProgressView.from_snapshot(snapshot)
        except Exception as error:  # noqa: BLE001 - reads fail closed
            return self._failed(error)

    def _miss(self) -> None:
        _log("progress_read_miss", logging.DEBUG)
        return None

    def _failed(self, error: BaseException) -> None:
        _log("progress_read_failed", logging.WARNING, exception_type=type(error).__name__)
        return None


def _log(outcome: str, level: int, **fields: object) -> None:
    try:
        log_operation(logger, operation=_OPERATION, outcome=outcome, level=level, **fields)
    except Exception:  # noqa: BLE001 - diagnostics never change a read
        return
