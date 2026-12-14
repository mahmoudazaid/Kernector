"""Pipeline-facing progress reporting for the active operation (ADR 0019 §3).

Pipelines import only :func:`report_stage`, :func:`mark_awaiting_input`, and
:func:`mark_cancelled`. They never start operations. Every call is a no-op
when no tracked operation is bound to the current context, and every failure
is logged and swallowed so progress can never change a business result.

The active handle lives in a ``ContextVar``. Work handed to another thread must
run under ``contextvars.copy_context().run(...)``; a detached thread or task
without a copied context sees no active operation.
"""

from __future__ import annotations

import logging
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Protocol

from application.observability import log_operation
from domain.progress import OperationStatus

logger = logging.getLogger(__name__)

AWAITING_APPROVAL_STAGE = "awaiting_approval"


class OperationSink(Protocol):
    """Receives updates for the operation it registered (the lifecycle)."""

    def apply_stage(
        self,
        active: ActiveOperation,
        stage: str,
        processed: int | None,
        total: int | None,
    ) -> None: ...

    def apply_terminal(
        self,
        active: ActiveOperation,
        *,
        status: OperationStatus,
        stage: str | None,
        error_code: str | None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class ActiveOperation:
    """Context-bound handle ``{workspace_id, operation_id, update_token, nesting_depth}``.

    An untracked marker (no sink/token) is bound for untracked calls so nested
    ``track`` calls attach to it instead of registering a second record.
    """

    sink: OperationSink | None = field(repr=False)
    kind: str | None
    workspace_id: str | None = field(repr=False)
    operation_id: str | None = field(repr=False)
    update_token: str | None = field(repr=False)
    nesting_depth: int = 0

    @property
    def tracked(self) -> bool:
        """Whether updates reach a ledger record."""
        return self.sink is not None and self.update_token is not None


_ACTIVE: ContextVar[ActiveOperation | None] = ContextVar(
    "kernector_active_operation", default=None
)


def report_stage(
    stage: str,
    *,
    processed: int | None = None,
    total: int | None = None,
) -> None:
    """Report that the active operation entered *stage*.

    Args:
        stage: Registered stage for the active kind; anything else is ignored.
        processed: Optional items completed so far (non-negative).
        total: Optional item total (non-negative) when known.
    """
    active = _ACTIVE.get()
    if active is None or not active.tracked or active.sink is None:
        return
    try:
        active.sink.apply_stage(active, stage, processed, total)
    except Exception as error:  # noqa: BLE001 - progress is fail-open
        _log_write_failure(error)


def mark_awaiting_input() -> None:
    """End the active operation as ``awaiting_input`` at ``awaiting_approval``.

    Used when a chat turn pauses for human approval (ADR 0019 §6).
    """
    _terminal(OperationStatus.AWAITING_INPUT, stage=AWAITING_APPROVAL_STAGE, error_code=None)


def mark_cancelled(*, error_code: str) -> None:
    """End the active operation as ``cancelled`` with a safe *error_code*."""
    _terminal(OperationStatus.CANCELLED, stage=None, error_code=error_code)


def has_active_operation() -> bool:
    """Return whether a tracked operation is bound to the current context."""
    active = _ACTIVE.get()
    return active is not None and active.tracked


def clear_active_operation() -> None:
    """Force-clear the binding (tests and last-resort cleanup only)."""
    _ACTIVE.set(None)


def _current_active() -> ActiveOperation | None:
    return _ACTIVE.get()


def _bind_active(active: ActiveOperation) -> Token[ActiveOperation | None]:
    return _ACTIVE.set(active)


def _reset_active(token: Token[ActiveOperation | None]) -> None:
    _ACTIVE.reset(token)


def _terminal(
    status: OperationStatus, *, stage: str | None, error_code: str | None
) -> None:
    active = _ACTIVE.get()
    if active is None or not active.tracked or active.sink is None:
        return
    try:
        active.sink.apply_terminal(
            active, status=status, stage=stage, error_code=error_code
        )
    except Exception as error:  # noqa: BLE001 - progress is fail-open
        _log_write_failure(error)


def _log_write_failure(error: BaseException) -> None:
    try:
        log_operation(
            logger,
            operation="operation_progress",
            outcome="progress_write_failed",
            level=logging.WARNING,
            exception_type=type(error).__name__,
        )
    except Exception:  # noqa: BLE001 - diagnostics never affect business work
        return
