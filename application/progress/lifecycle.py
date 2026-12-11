"""The single component that starts and ends tracked operations (ADR 0019 §1, §3).

Entry points (HTTP today; MCP, CLI, and jobs later) supply an owner, kind,
operation id, and optional subject. The lifecycle owns id validation,
registration, nesting, context binding, terminal status, failure codes,
capacity diagnostics, and failure isolation. It knows no transport.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from contextvars import Token
from dataclasses import replace
from types import TracebackType

from application.observability import log_operation
from application.progress.failure_codes import classify_failure as _default_classifier
from application.progress.operation_ids import parse_operation_id
from application.progress.reporting import (
    ActiveOperation,
    _bind_active,
    _current_active,
    _reset_active,
)
from domain.progress import (
    ERROR_OPERATION_FAILED,
    SAFE_ERROR_CODES,
    SUBJECT_MAX_LENGTH,
    OperationCounts,
    OperationOwner,
    OperationProgressStore,
    OperationStatus,
    ProgressVocabulary,
    RegistrationRejection,
    Rejected,
    is_valid_name,
)

logger = logging.getLogger(__name__)

_OPERATION = "operation_progress"
_UNTRACKED = ActiveOperation(
    sink=None, kind=None, workspace_id=None, operation_id=None, update_token=None
)


class OperationLifecycle:
    """Start, observe, and end operations on one configured store.

    Args:
        store: The process's ``OperationProgressStore``.
        vocabulary: Registered kinds and stages.
        classify_failure: Maps a raised exception to a safe ``error_code``.
        monotonic: Monotonic clock for capacity-warning rate limiting.
        capacity_log_interval_seconds: Minimum seconds between
            ``untracked_capacity`` warnings.
    """

    def __init__(
        self,
        store: OperationProgressStore,
        vocabulary: ProgressVocabulary,
        *,
        classify_failure: Callable[[BaseException], str] = _default_classifier,
        monotonic: Callable[[], float] = time.monotonic,
        capacity_log_interval_seconds: float = 60.0,
    ) -> None:
        self._store = store
        self._vocabulary = vocabulary
        self._classify_failure = classify_failure
        self._monotonic = monotonic
        self._capacity_interval = capacity_log_interval_seconds
        self._capacity_lock = threading.Lock()
        self._capacity_warned_at: float | None = None
        self._capacity_pending = False

    def track(
        self,
        owner: OperationOwner | None,
        *,
        kind: str,
        operation_id: str | None,
        subject: str | None = None,
    ) -> TrackedOperation:
        """Return a context manager that tracks the enclosed call.

        Usable with ``with`` and ``async with``. A missing, invalid, or
        duplicate id, an untrackable owner, an unknown kind, full capacity, or
        any ledger error leaves the call untracked; the call itself always
        runs and its result or exception is never altered.

        Args:
            owner: Trusted workspace and principal, or ``None`` when unknown.
            kind: Registered operation kind.
            operation_id: Untrusted raw id from the entry point (UUIDv4).
            subject: Optional server-set opaque id (dropped above 256 chars).

        Returns:
            TrackedOperation: The context manager for this call.
        """
        return TrackedOperation(
            self, owner=owner, kind=kind, raw_operation_id=operation_id, subject=subject
        )

    # --- OperationSink -----------------------------------------------------

    def apply_stage(
        self,
        active: ActiveOperation,
        stage: str,
        processed: int | None,
        total: int | None,
    ) -> None:
        """Validate and record a stage/count update for *active*."""
        kind = active.kind or ""
        if not is_valid_name(stage) or not self._vocabulary.allows(kind, stage):
            self._log("progress_stage_ignored", logging.DEBUG, progress_kind=kind)
            return
        counts: OperationCounts | None = None
        if processed is not None or total is not None:
            try:
                counts = OperationCounts(processed, total)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                self._log("progress_counts_ignored", logging.DEBUG, progress_kind=kind)
                return
        self._store.update(
            active.workspace_id or "",
            active.operation_id or "",
            update_token=active.update_token or "",
            stage=stage,
            counts=counts,
        )

    def apply_terminal(
        self,
        active: ActiveOperation,
        *,
        status: OperationStatus,
        stage: str | None,
        error_code: str | None,
    ) -> None:
        """Record an explicit terminal outcome signalled by the pipeline."""
        kind = active.kind or ""
        if stage is not None and (
            not is_valid_name(stage) or not self._vocabulary.allows(kind, stage)
        ):
            self._log("progress_stage_ignored", logging.DEBUG, progress_kind=kind)
            return
        if error_code is not None and error_code not in SAFE_ERROR_CODES:
            self._log("progress_error_code_ignored", logging.DEBUG, progress_kind=kind)
            return
        self._store.finish(
            active.workspace_id or "",
            active.operation_id or "",
            update_token=active.update_token or "",
            status=status,
            stage=stage,
            error_code=error_code,
        )

    # --- internals ---------------------------------------------------------

    def _start(
        self,
        owner: OperationOwner | None,
        kind: str,
        raw_operation_id: str | None,
        subject: str | None,
    ) -> ActiveOperation:
        if raw_operation_id is None:
            return _UNTRACKED
        try:
            operation_id = parse_operation_id(raw_operation_id)
            if operation_id is None:
                self._log("untracked_invalid_id", logging.INFO)
                return _UNTRACKED
            if owner is None or not owner.is_trackable:
                self._log("untracked_no_owner", logging.INFO)
                return _UNTRACKED
            if not is_valid_name(kind) or not self._vocabulary.has_kind(kind):
                self._log("untracked_invalid_kind", logging.WARNING)
                return _UNTRACKED
            safe_subject = (
                subject
                if isinstance(subject, str) and 0 < len(subject) <= SUBJECT_MAX_LENGTH
                else None
            )
            result = self._store.register(
                owner, operation_id=operation_id, kind=kind, subject=safe_subject
            )
        except Exception as error:  # noqa: BLE001 - progress is fail-open
            self._log(
                "progress_write_failed",
                logging.WARNING,
                exception_type=type(error).__name__,
            )
            return _UNTRACKED
        if isinstance(result, Rejected):
            if result.reason is RegistrationRejection.CAPACITY:
                self._note_capacity_rejected(kind)
            else:
                self._log("untracked_duplicate_id", logging.INFO, progress_kind=kind)
            return _UNTRACKED
        self._note_registered(kind)
        return ActiveOperation(
            sink=self,
            kind=kind,
            workspace_id=owner.workspace_id,
            operation_id=operation_id,
            update_token=result.update_token,
        )

    def _finalize(self, active: ActiveOperation, error: BaseException | None) -> None:
        if error is None:
            status, code = OperationStatus.SUCCEEDED, None
        else:
            status, code = OperationStatus.FAILED, self._failure_code(error)
        self._store.finish(
            active.workspace_id or "",
            active.operation_id or "",
            update_token=active.update_token or "",
            status=status,
            error_code=code,
        )

    def _failure_code(self, error: BaseException) -> str:
        if not isinstance(error, Exception):
            return ERROR_OPERATION_FAILED
        try:
            code = self._classify_failure(error)
        except Exception:  # noqa: BLE001 - mapping must not change the outcome
            return ERROR_OPERATION_FAILED
        return code if code in SAFE_ERROR_CODES else ERROR_OPERATION_FAILED

    def _note_capacity_rejected(self, kind: str) -> None:
        now = self._monotonic()
        with self._capacity_lock:
            self._capacity_pending = True
            due = (
                self._capacity_warned_at is None
                or now - self._capacity_warned_at >= self._capacity_interval
            )
            if due:
                self._capacity_warned_at = now
        if due:
            self._log("untracked_capacity", logging.WARNING, progress_kind=kind)

    def _note_registered(self, kind: str) -> None:
        with self._capacity_lock:
            recovered = self._capacity_pending
            self._capacity_pending = False
        if recovered:
            self._log("capacity_recovered", logging.INFO, progress_kind=kind)
        self._log("registered", logging.DEBUG, progress_kind=kind)

    def _log(self, outcome: str, level: int, **fields: object) -> None:
        kind = fields.get("progress_kind")
        if kind is not None and not is_valid_name(kind):
            fields.pop("progress_kind")
        try:
            log_operation(logger, operation=_OPERATION, outcome=outcome, level=level, **fields)
        except Exception:  # noqa: BLE001 - diagnostics never affect business work
            return


class TrackedOperation:
    """Sync/async context manager returned by :meth:`OperationLifecycle.track`."""

    __slots__ = ("_lifecycle", "_owner", "_kind", "_raw", "_subject", "_active", "_token")

    def __init__(
        self,
        lifecycle: OperationLifecycle,
        *,
        owner: OperationOwner | None,
        kind: str,
        raw_operation_id: str | None,
        subject: str | None,
    ) -> None:
        self._lifecycle = lifecycle
        self._owner = owner
        self._kind = kind
        self._raw = raw_operation_id
        self._subject = subject
        self._active: ActiveOperation = _UNTRACKED
        self._token: Token[ActiveOperation | None] | None = None

    def __enter__(self) -> TrackedOperation:
        current = _current_active()
        if current is not None:
            # Nested call in the same context attaches; it never registers.
            self._active = replace(current, nesting_depth=current.nesting_depth + 1)
        else:
            self._active = self._lifecycle._start(
                self._owner, self._kind, self._raw, self._subject
            )
        self._token = _bind_active(self._active)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        try:
            if self._active.tracked and self._active.nesting_depth == 0:
                self._lifecycle._finalize(self._active, exc)
        except Exception as error:  # noqa: BLE001 - cleanup is fail-open
            self._lifecycle._log(
                "progress_cleanup_failed",
                logging.WARNING,
                exception_type=type(error).__name__,
            )
        finally:
            self._unbind()
        return False

    async def __aenter__(self) -> TrackedOperation:
        return self.__enter__()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        return self.__exit__(exc_type, exc, traceback)

    def _unbind(self) -> None:
        token, self._token = self._token, None
        if token is None:
            return
        try:
            _reset_active(token)
        except Exception as error:  # noqa: BLE001 - cleanup is fail-open
            self._lifecycle._log(
                "progress_cleanup_failed",
                logging.WARNING,
                exception_type=type(error).__name__,
            )
