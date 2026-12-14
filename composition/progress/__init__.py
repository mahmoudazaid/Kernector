"""One progress store, lifecycle, vocabulary, and read policy per process (ADR 0019).

The in-memory ledger is the only wired production ``OperationProgressStore``
for #322. A shared-storage adapter would be selected here by setting.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from application.observability import log_operation
from application.progress.failure_codes import CLIENT_ERRORS, classify_failure
from application.progress.lifecycle import OperationLifecycle
from application.progress.read import (
    CreatorOnlyReadPolicy,
    GetOperationProgress,
    MembershipReader,
)
from application.progress.vocabulary import ProgressVocabularyRegistry
from composition.progress.vocabulary import (
    CHAT_TURN,
    CONNECTOR_SYNC,
    DOCUMENT_INGEST,
    register_default_vocabulary,
)
from composition.test_design.errors import TestDesignValidationError
from domain.progress import OperationProgressStore, OperationReadPolicy
from infrastructure.config import Settings
from infrastructure.progress.memory_store import InMemoryOperationProgressStore

logger = logging.getLogger(__name__)

_EVENT_FIELDS = {
    "operation_abandoned": "abandoned_count",
    "operation_evicted": "evicted_count",
}


@dataclass(frozen=True, slots=True)
class ProgressRuntime:
    """Process-wide progress wiring shared by every tracked entry point."""

    store: OperationProgressStore
    vocabulary: ProgressVocabularyRegistry
    lifecycle: OperationLifecycle
    read_policy: OperationReadPolicy

    def get_operation_progress(
        self,
        memberships: MembershipReader,
        *,
        membership_independent: Callable[[str], bool] | None = None,
    ) -> GetOperationProgress:
        """Build the read use case bound to *memberships*."""
        return GetOperationProgress(
            self.store,
            self.read_policy,
            memberships,
            membership_independent=membership_independent,
        )


def build_progress_runtime(
    settings: Settings,
    *,
    clock: Callable[[], datetime] | None = None,
) -> ProgressRuntime:
    """Wire the in-memory ledger from validated ``OPERATION_PROGRESS_*`` settings."""
    store = InMemoryOperationProgressStore(
        max_records=settings.operation_progress_max_records,
        retention_seconds=settings.operation_progress_retention_seconds,
        stale_running_seconds=settings.operation_progress_stale_running_seconds,
        clock=clock,
        on_event=_log_store_event,
    )
    vocabulary = ProgressVocabularyRegistry()
    register_default_vocabulary(vocabulary)
    return ProgressRuntime(
        store=store,
        vocabulary=vocabulary,
        lifecycle=OperationLifecycle(
            store,
            vocabulary,
            classify_failure=partial(
                classify_failure,
                client_errors=(*CLIENT_ERRORS, TestDesignValidationError),
            ),
        ),
        read_policy=CreatorOnlyReadPolicy(),
    )


def _log_store_event(name: str, count: int) -> None:
    field = _EVENT_FIELDS.get(name)
    if field is None:
        return
    log_operation(
        logger,
        operation="operation_progress",
        outcome=name,
        level=logging.WARNING if name == "operation_abandoned" else logging.INFO,
        **{field: count},
    )


__all__ = [
    "CHAT_TURN",
    "CONNECTOR_SYNC",
    "DOCUMENT_INGEST",
    "ProgressRuntime",
    "build_progress_runtime",
]
