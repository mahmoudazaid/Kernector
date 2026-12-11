"""A new connector extends progress vocabulary without editing domain core (ADR 0019 §12)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from application.progress.lifecycle import OperationLifecycle
from application.progress.read import CreatorOnlyReadPolicy, GetOperationProgress
from application.progress.reporting import report_stage
from application.progress.vocabulary import ProgressVocabularyRegistry
from composition.progress.vocabulary import (
    CHAT_TURN,
    CONNECTOR_SYNC,
    DOCUMENT_INGEST,
    register_default_vocabulary,
)
from domain.progress import OperationOwner, OperationReader
from infrastructure.progress.memory_store import InMemoryOperationProgressStore

REPO_ROOT = Path(__file__).resolve().parents[3]
OWNER = OperationOwner(workspace_id="ws", principal_id="usr")
READER = OperationReader(workspace_id="ws", principal_id="usr")
OP = "55555555-5555-4555-8555-555555555555"


@dataclass(frozen=True)
class _Membership:
    status: str = "active"


class _Members:
    def get_membership(self, principal_id: str, workspace_id: str) -> _Membership:
        return _Membership()


class FakeConfluenceConnector:
    """Test-only connector that brings its own stage word."""

    STAGES = ("fetching_attachments",)

    @classmethod
    def register_progress(cls, registry: ProgressVocabularyRegistry) -> None:
        registry.register(CONNECTOR_SYNC, cls.STAGES)

    def sync(self) -> str:
        report_stage("listing", processed=0)
        report_stage("fetching_attachments", processed=1, total=2)
        return "ok"


@pytest.fixture
def store() -> InMemoryOperationProgressStore:
    return InMemoryOperationProgressStore(
        max_records=10, retention_seconds=900, stale_running_seconds=7200
    )


def test_default_vocabulary_covers_tracked_kinds() -> None:
    registry = ProgressVocabularyRegistry()
    register_default_vocabulary(registry)
    assert registry.stages_for(CONNECTOR_SYNC) >= {
        "listing",
        "syncing_document",
        "chunking",
        "embedding",
        "indexing",
        "reconciling",
        "finalizing",
    }
    assert registry.stages_for(DOCUMENT_INGEST) >= {
        "validating",
        "parsing",
        "chunking",
        "embedding",
        "indexing",
        "finalizing",
    }
    assert registry.stages_for(CHAT_TURN) >= {
        "routing",
        "clarifying",
        "retrieving",
        "planning_tool",
        "awaiting_approval",
        "running_tool",
        "generating",
    }


def test_fake_connector_stage_flows_end_to_end(
    store: InMemoryOperationProgressStore,
) -> None:
    registry = ProgressVocabularyRegistry()
    register_default_vocabulary(registry)
    FakeConfluenceConnector.register_progress(registry)
    lifecycle = OperationLifecycle(store, registry)
    with lifecycle.track(OWNER, kind=CONNECTOR_SYNC, operation_id=OP, subject="confluence"):
        assert FakeConfluenceConnector().sync() == "ok"
    view = GetOperationProgress(store, CreatorOnlyReadPolicy(), _Members()).execute(READER, OP)
    assert view is not None
    assert view.stage == "fetching_attachments"
    assert view.counts is not None and view.counts.processed == 1


def test_unregistered_stage_from_connector_is_ignored(
    store: InMemoryOperationProgressStore,
) -> None:
    registry = ProgressVocabularyRegistry()
    register_default_vocabulary(registry)
    lifecycle = OperationLifecycle(store, registry)
    with lifecycle.track(OWNER, kind=CONNECTOR_SYNC, operation_id=OP):
        assert FakeConfluenceConnector().sync() == "ok"
    snapshot = store.get("ws", OP)
    assert snapshot is not None
    assert snapshot.stage == "listing"


@pytest.mark.parametrize("bad", ["Fetching", "fetching-attachments", "", "9lives", "a" * 49])
def test_registry_rejects_words_outside_the_core_pattern(bad: str) -> None:
    registry = ProgressVocabularyRegistry()
    with pytest.raises(ValueError):
        registry.register(CONNECTOR_SYNC, (bad,))
    with pytest.raises(ValueError):
        registry.register(bad, ("listing",))


def test_domain_core_stays_free_of_provider_vocabulary() -> None:
    for module in sorted((REPO_ROOT / "domain" / "progress").rglob("*.py")):
        text = module.read_text(encoding="utf-8").lower()
        for word in ("github", "jira", "google", "drive", "confluence", "fetching_attachments", "listing", "syncing_document"):
            assert word not in text, (module.name, word)
