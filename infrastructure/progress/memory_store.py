"""Process-local operation progress ledger (ADR 0019 §9).

The single production ``OperationProgressStore`` for #322. Records live only in
this process and are lost on restart. All mutations run under one lock for
short critical sections.
"""

from __future__ import annotations

import hmac
import itertools
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from domain.progress import (
    ERROR_OPERATION_ABANDONED,
    OperationCounts,
    OperationOwner,
    OperationSnapshot,
    OperationStatus,
    Registered,
    RegistrationRejection,
    RegistrationResult,
    Rejected,
)

ProgressEventHook = Callable[[str, int], None]

# Global retention/abandonment sweeps are throttled; the record being read or
# written is always checked exactly.
_SWEEP_INTERVAL_SECONDS = 1.0


@dataclass(slots=True)
class _Record:
    workspace_id: str
    operation_id: str
    principal_id: str
    update_token: str
    kind: str
    subject: str | None
    order: int
    started_at: datetime
    updated_at: datetime
    status: OperationStatus = OperationStatus.RUNNING
    stage: str | None = None
    counts: OperationCounts | None = None
    error_code: str | None = None
    completed_at: datetime | None = None
    sequence: int = 1

    def snapshot(self) -> OperationSnapshot:
        return OperationSnapshot(
            workspace_id=self.workspace_id,
            operation_id=self.operation_id,
            principal_id=self.principal_id,
            kind=self.kind,
            stage=self.stage,
            subject=self.subject,
            status=self.status,
            sequence=self.sequence,
            counts=self.counts,
            error_code=self.error_code,
            started_at=self.started_at,
            updated_at=self.updated_at,
            completed_at=self.completed_at,
        )


class InMemoryOperationProgressStore:
    """Bounded in-memory ``OperationProgressStore``.

    Args:
        max_records: Hard cap on records of every status.
        retention_seconds: How long a non-running record stays readable after
            ``completed_at``.
        stale_running_seconds: Running records silent for longer than this are
            abandoned (``failed`` / ``operation_abandoned``). Progress only.
        clock: Timezone-aware UTC clock.
        token_factory: Produces opaque ``update_token`` values.
        on_event: Optional counter hook (``operation_abandoned``,
            ``operation_evicted``). Receives no identifiers. Errors are ignored.

    Raises:
        ValueError: A limit is not a positive integer.
    """

    def __init__(
        self,
        *,
        max_records: int,
        retention_seconds: int,
        stale_running_seconds: int,
        clock: Callable[[], datetime] | None = None,
        token_factory: Callable[[], str] | None = None,
        on_event: ProgressEventHook | None = None,
    ) -> None:
        for name, value in (
            ("max_records", max_records),
            ("retention_seconds", retention_seconds),
            ("stale_running_seconds", stale_running_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        self._max_records = max_records
        self._retention = retention_seconds
        self._stale = stale_running_seconds
        self._clock = clock or (lambda: datetime.now(UTC))
        self._token_factory = token_factory or (lambda: secrets.token_urlsafe(32))
        self._on_event = on_event
        self._records: dict[tuple[str, str], _Record] = {}
        self._order = itertools.count()
        self._lock = threading.RLock()
        self._last_sweep: datetime | None = None

    def __repr__(self) -> str:
        return (
            "InMemoryOperationProgressStore("
            f"max_records={self._max_records}, records={len(self._records)})"
        )

    def register(
        self,
        owner: OperationOwner,
        *,
        operation_id: str,
        kind: str,
        subject: str | None,
    ) -> RegistrationResult:
        """Atomically create a running record when the key is absent."""
        events: list[tuple[str, int]] = []
        with self._lock:
            now = self._clock()
            self._sweep(now, events)
            key = (owner.workspace_id, operation_id)
            if key in self._records:
                result: RegistrationResult = Rejected(RegistrationRejection.DUPLICATE)
            elif len(self._records) >= self._max_records and not self._evict_for(
                owner, events
            ):
                result = Rejected(RegistrationRejection.CAPACITY)
            else:
                token = self._token_factory()
                self._records[key] = _Record(
                    workspace_id=owner.workspace_id,
                    operation_id=operation_id,
                    principal_id=owner.principal_id,
                    update_token=token,
                    kind=kind,
                    subject=subject,
                    order=next(self._order),
                    started_at=now,
                    updated_at=now,
                )
                result = Registered(token)
        self._emit(events)
        return result

    def update(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        update_token: str,
        stage: str | None = None,
        counts: OperationCounts | None = None,
    ) -> bool:
        """Apply a token-gated update to a running record; renews the heartbeat."""
        events: list[tuple[str, int]] = []
        with self._lock:
            now = self._clock()
            record = self._writable(workspace_id, operation_id, update_token, now, events)
            if record is not None:
                if stage is not None:
                    record.stage = stage
                if counts is not None:
                    record.counts = counts
                record.updated_at = now
                record.sequence += 1
        self._emit(events)
        return record is not None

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
        """Move a running record to a terminal status (token-gated, once)."""
        if not isinstance(status, OperationStatus) or not status.is_terminal:
            return False
        events: list[tuple[str, int]] = []
        with self._lock:
            now = self._clock()
            record = self._writable(workspace_id, operation_id, update_token, now, events)
            if record is not None:
                record.status = status
                if stage is not None:
                    record.stage = stage
                record.error_code = error_code
                record.updated_at = now
                record.completed_at = now
                record.sequence += 1
        self._emit(events)
        return record is not None

    def get(self, workspace_id: str, operation_id: str) -> OperationSnapshot | None:
        """Return the record for this workspace, or ``None`` when absent/expired."""
        events: list[tuple[str, int]] = []
        with self._lock:
            now = self._clock()
            record = self._live(workspace_id, operation_id, now, events)
            snapshot = None if record is None else record.snapshot()
        self._emit(events)
        return snapshot

    # --- internals (caller holds the lock) ---------------------------------

    def _writable(
        self,
        workspace_id: str,
        operation_id: str,
        update_token: str,
        now: datetime,
        events: list[tuple[str, int]],
    ) -> _Record | None:
        record = self._live(workspace_id, operation_id, now, events)
        if record is None or record.status is not OperationStatus.RUNNING:
            return None
        if not isinstance(update_token, str) or not hmac.compare_digest(
            record.update_token.encode(), update_token.encode()
        ):
            return None
        return record

    def _live(
        self,
        workspace_id: str,
        operation_id: str,
        now: datetime,
        events: list[tuple[str, int]],
    ) -> _Record | None:
        if self._last_sweep is None or (
            (now - self._last_sweep).total_seconds() >= _SWEEP_INTERVAL_SECONDS
        ):
            self._sweep(now, events)
        key = (workspace_id, operation_id)
        record = self._records.get(key)
        if record is None:
            return None
        if self._abandon_if_stale(record, now):
            events.append(("operation_abandoned", 1))
        if self._expired(record, now):
            del self._records[key]
            return None
        return record

    def _sweep(self, now: datetime, events: list[tuple[str, int]]) -> None:
        self._last_sweep = now
        abandoned = 0
        expired: list[tuple[str, str]] = []
        for key, record in self._records.items():
            if self._abandon_if_stale(record, now):
                abandoned += 1
            elif self._expired(record, now):
                expired.append(key)
        for key in expired:
            del self._records[key]
        if abandoned:
            events.append(("operation_abandoned", abandoned))

    def _abandon_if_stale(self, record: _Record, now: datetime) -> bool:
        if record.status is not OperationStatus.RUNNING:
            return False
        if (now - record.updated_at).total_seconds() <= self._stale:
            return False
        record.status = OperationStatus.FAILED
        record.error_code = ERROR_OPERATION_ABANDONED
        record.updated_at = now
        record.completed_at = now
        record.sequence += 1
        return True

    def _expired(self, record: _Record, now: datetime) -> bool:
        if record.completed_at is None:
            return False
        return (now - record.completed_at).total_seconds() >= self._retention

    def _evict_for(self, owner: OperationOwner, events: list[tuple[str, int]]) -> bool:
        """Free one slot inside *owner*'s workspace; never touch running records."""
        own: _Record | None = None
        oldest: _Record | None = None
        for record in self._records.values():
            if (
                record.workspace_id != owner.workspace_id
                or record.status is OperationStatus.RUNNING
            ):
                continue
            if oldest is None or record.order < oldest.order:
                oldest = record
            if record.principal_id == owner.principal_id and (
                own is None or record.order < own.order
            ):
                own = record
        victim = own or oldest
        if victim is None:
            return False
        del self._records[(victim.workspace_id, victim.operation_id)]
        events.append(("operation_evicted", 1))
        return True

    def _emit(self, events: list[tuple[str, int]]) -> None:
        if self._on_event is None:
            return
        for name, count in events:
            try:
                self._on_event(name, count)
            except Exception:  # noqa: BLE001 - diagnostics never affect the ledger
                continue
