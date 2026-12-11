"""Operation progress records and vocabulary rules (ADR 0019 §2, §12).

Domain-agnostic: no provider, connector, or transport words live here. Kinds
and stages are registered at composition time through ``ProgressVocabulary``.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass
from datetime import datetime

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,47}", re.ASCII)
SUBJECT_MAX_LENGTH = 256

ERROR_INVALID_REQUEST = "invalid_request"
ERROR_NOT_CONFIGURED = "not_configured"
ERROR_AUTH_FAILED = "auth_failed"
ERROR_RATE_LIMITED = "rate_limited"
ERROR_UNAVAILABLE = "unavailable"
ERROR_OPERATION_FAILED = "operation_failed"
ERROR_OPERATION_ABANDONED = "operation_abandoned"
ERROR_APPROVAL_REJECTED = "approval_rejected"

SAFE_ERROR_CODES: frozenset[str] = frozenset(
    {
        ERROR_INVALID_REQUEST,
        ERROR_NOT_CONFIGURED,
        ERROR_AUTH_FAILED,
        ERROR_RATE_LIMITED,
        ERROR_UNAVAILABLE,
        ERROR_OPERATION_FAILED,
        ERROR_OPERATION_ABANDONED,
        ERROR_APPROVAL_REJECTED,
    }
)


def is_valid_name(value: object) -> bool:
    """Return whether *value* matches the kind/stage pattern ``^[a-z][a-z0-9_]{0,47}$``."""
    return isinstance(value, str) and NAME_PATTERN.fullmatch(value) is not None


class OperationStatus(enum.StrEnum):
    """Progress status. Every value except ``running`` is terminal for mutation."""

    RUNNING = "running"
    AWAITING_INPUT = "awaiting_input"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        """Whether the status accepts no further updates."""
        return self is not OperationStatus.RUNNING


@dataclass(frozen=True, slots=True)
class OperationOwner:
    """Trusted workspace and principal that start an operation.

    Attributes:
        workspace_id (str): Trusted workspace; part of the record key.
        principal_id (str): Creator recorded for read authorization.
    """

    workspace_id: str
    principal_id: str

    @property
    def is_trackable(self) -> bool:
        """An owner with an empty workspace or principal is never tracked."""
        return bool(
            isinstance(self.workspace_id, str)
            and self.workspace_id.strip()
            and isinstance(self.principal_id, str)
            and self.principal_id.strip()
        )


@dataclass(frozen=True, slots=True)
class OperationReader:
    """Trusted workspace and principal asking to read progress."""

    workspace_id: str
    principal_id: str


@dataclass(frozen=True, slots=True)
class OperationCounts:
    """Optional item counts. ``total`` is ``None`` when not yet known.

    Raises:
        ValueError: A count is negative or not an ``int``.
    """

    processed: int
    total: int | None = None

    def __post_init__(self) -> None:
        if not _non_negative_int(self.processed):
            raise ValueError("processed must be a non-negative integer")
        if self.total is not None and not _non_negative_int(self.total):
            raise ValueError("total must be a non-negative integer or None")


@dataclass(frozen=True, slots=True)
class OperationSnapshot:
    """Read-only copy of one ledger record.

    Never carries the internal ``update_token``. ``workspace_id`` and
    ``principal_id`` are for authorization only and are never presented.
    """

    workspace_id: str
    operation_id: str
    principal_id: str
    kind: str
    stage: str | None
    subject: str | None
    status: OperationStatus
    sequence: int
    counts: OperationCounts | None
    error_code: str | None
    started_at: datetime
    updated_at: datetime
    completed_at: datetime | None


def _non_negative_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0
