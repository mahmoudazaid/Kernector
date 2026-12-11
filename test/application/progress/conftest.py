"""Shared fixtures for application-level progress tests."""

from __future__ import annotations

import pytest

from application.progress.lifecycle import OperationLifecycle
from application.progress.reporting import clear_active_operation
from application.progress.vocabulary import ProgressVocabularyRegistry
from domain.progress import OperationOwner
from infrastructure.progress.memory_store import InMemoryOperationProgressStore
from test.infrastructure.progress.store_contract import FakeClock

WS = "ws_main"
ALICE = OperationOwner(workspace_id=WS, principal_id="usr_alice")
BOB = OperationOwner(workspace_id=WS, principal_id="usr_bob")
OP_1 = "11111111-1111-4111-8111-111111111111"
OP_2 = "22222222-2222-4222-8222-222222222222"
OP_3 = "33333333-3333-4333-8333-333333333333"


@pytest.fixture(autouse=True)
def _no_leaked_operation() -> None:
    clear_active_operation()
    yield
    clear_active_operation()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def store(clock: FakeClock) -> InMemoryOperationProgressStore:
    return InMemoryOperationProgressStore(
        max_records=100,
        retention_seconds=900,
        stale_running_seconds=7200,
        clock=clock,
    )


@pytest.fixture
def vocabulary() -> ProgressVocabularyRegistry:
    registry = ProgressVocabularyRegistry()
    registry.register(
        "connector_sync",
        ("listing", "syncing_document", "chunking", "embedding", "indexing", "finalizing"),
    )
    registry.register("chat_turn", ("routing", "generating", "awaiting_approval", "running_tool"))
    return registry


@pytest.fixture
def lifecycle(
    store: InMemoryOperationProgressStore, vocabulary: ProgressVocabularyRegistry
) -> OperationLifecycle:
    return OperationLifecycle(store, vocabulary)
