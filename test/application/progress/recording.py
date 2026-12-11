"""Helpers that record every accepted progress update for pipeline tests."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from application.progress.lifecycle import OperationLifecycle
from application.progress.vocabulary import ProgressVocabularyRegistry
from composition.progress.vocabulary import register_default_vocabulary
from domain.progress import OperationCounts, OperationOwner
from infrastructure.progress.memory_store import InMemoryOperationProgressStore

OWNER = OperationOwner(workspace_id="ws_pipeline", principal_id="usr_pipeline")
OP = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"


class RecordingProgressStore(InMemoryOperationProgressStore):
    """In-memory ledger that also keeps every accepted stage/count update."""

    def __init__(
        self,
        *,
        clock: Callable[[], datetime] | None = None,
        stale_running_seconds: int = 7200,
    ) -> None:
        super().__init__(
            max_records=100,
            retention_seconds=900,
            stale_running_seconds=stale_running_seconds,
            clock=clock,
        )
        self.updates: list[tuple[str | None, OperationCounts | None]] = []

    def update(self, workspace_id, operation_id, *, update_token, stage=None, counts=None):  # type: ignore[override]
        accepted = super().update(
            workspace_id,
            operation_id,
            update_token=update_token,
            stage=stage,
            counts=counts,
        )
        if accepted:
            self.updates.append((stage, counts))
        return accepted

    @property
    def stages(self) -> list[str | None]:
        return [stage for stage, _ in self.updates]

    def snapshot(self):
        return self.get(OWNER.workspace_id, OP)


def default_lifecycle(store: InMemoryOperationProgressStore) -> OperationLifecycle:
    registry = ProgressVocabularyRegistry()
    register_default_vocabulary(registry)
    return OperationLifecycle(store, registry)


def dedupe(stages: list[str | None]) -> list[str | None]:
    """Collapse consecutive repeats so order assertions stay readable."""
    out: list[str | None] = []
    for stage in stages:
        if not out or out[-1] != stage:
            out.append(stage)
    return out
