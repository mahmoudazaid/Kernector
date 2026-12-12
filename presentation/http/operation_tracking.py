"""HTTP adapter for shared operation progress (ADR 0019 §1, §5).

The only module that reads ``X-Kernector-Operation-Id``. It hands the raw
value and the already-authorized caller to ``OperationLifecycle.track``; all
validation, registration, and outcome rules live in the lifecycle. Tracking
never resolves the session itself and never changes a POST response.
"""

from __future__ import annotations

import contextlib
import logging
from contextlib import AbstractContextManager
from typing import Annotated

from fastapi import Depends, Header, Request

from application.observability import log_operation
from application.progress.lifecycle import OperationLifecycle
from domain.progress import OperationOwner
from presentation.http.deps import get_progress_runtime, trusted_caller_from_request

OPERATION_ID_HEADER = "X-Kernector-Operation-Id"

_LOG = logging.getLogger(__name__)
_HEADER_DESCRIPTION = (
    "Optional client-generated UUIDv4, new for every attempt. Enables polling "
    "GET /api/v1/operations/{operation_id} while this request runs. Missing, "
    "invalid, repeated, or duplicate values are ignored; the request itself is "
    "never affected."
)


class OperationTracking:
    """Per-request entry point that opens a tracked operation around a call."""

    def __init__(self, *, request: Request, raw_operation_id: str | None) -> None:
        self._request = request
        self._raw_operation_id = raw_operation_id

    def track(
        self, *, kind: str, subject: str | None = None
    ) -> AbstractContextManager[object]:
        """Return a context manager that tracks the enclosed business call.

        Args:
            kind: Registered operation kind.
            subject: Optional server-set opaque id (connector name or source id).

        Returns:
            The lifecycle context manager, or a no-op when progress is
            unavailable.
        """
        lifecycle = _lifecycle()
        if lifecycle is None:
            return contextlib.nullcontext()
        caller = trusted_caller_from_request(self._request)
        owner = (
            None
            if caller is None
            else OperationOwner(
                workspace_id=caller.workspace_id,
                principal_id=caller.principal.user_id,
            )
        )
        return lifecycle.track(
            owner, kind=kind, operation_id=self._raw_operation_id, subject=subject
        )


def get_operation_tracking(
    request: Request,
    operation_id: Annotated[
        str | None,
        Header(alias=OPERATION_ID_HEADER, description=_HEADER_DESCRIPTION),
    ] = None,
) -> OperationTracking:
    """Read every header value; a repeated header is passed on as invalid."""
    del operation_id  # Declared for OpenAPI; FastAPI keeps only the first value.
    values = request.headers.getlist(OPERATION_ID_HEADER)
    if not values:
        raw = None
    elif len(values) == 1:
        raw = values[0]
    else:
        raw = ",".join(values)
    return OperationTracking(request=request, raw_operation_id=raw)


OperationTrackingDep = Annotated[OperationTracking, Depends(get_operation_tracking)]


def _lifecycle() -> OperationLifecycle | None:
    try:
        return get_progress_runtime().lifecycle
    except Exception as error:  # noqa: BLE001 - progress never blocks business work
        try:
            log_operation(
                _LOG,
                operation="operation_progress",
                outcome="progress_unavailable",
                level=logging.WARNING,
                exception_type=type(error).__name__,
            )
        except Exception:  # noqa: BLE001
            pass
        return None
