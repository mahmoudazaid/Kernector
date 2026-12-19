"""Domain errors for contract change orchestration."""

from __future__ import annotations


class TransientComparisonError(Exception):
    """Engine infrastructure failed before any verified findings were committed.

    Callers must not persist durable evidence for this error. A later retry may
    succeed and then occupy the idempotency key.
    """

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)
