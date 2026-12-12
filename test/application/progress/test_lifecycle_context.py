"""ContextVar propagation, thread/task handoff, and detached writers (ADR 0019 §3)."""

from __future__ import annotations

import asyncio
import contextvars
import threading

import pytest

from application.progress.lifecycle import OperationLifecycle
from application.progress.reporting import has_active_operation, report_stage
from domain.progress import OperationStatus
from infrastructure.progress.memory_store import InMemoryOperationProgressStore
from test.application.progress.conftest import ALICE, OP_1, OP_2, WS


def test_copy_context_propagates_operation_to_worker_thread(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        context = contextvars.copy_context()
        worker = threading.Thread(target=context.run, args=(report_stage, "embedding"))
        worker.start()
        worker.join()
        snapshot = store.get(WS, OP_1)
        assert snapshot is not None and snapshot.stage == "embedding"


def test_plain_thread_without_copied_context_sees_no_operation(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    seen: list[bool] = []

    def probe() -> None:
        seen.append(has_active_operation())
        report_stage("embedding")

    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        worker = threading.Thread(target=probe)
        worker.start()
        worker.join()
        snapshot = store.get(WS, OP_1)
        assert snapshot is not None and snapshot.stage is None
    assert seen == [False]


def test_detached_writer_with_stale_context_cannot_mutate_terminal_record(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        leaked = contextvars.copy_context()
    finished = store.get(WS, OP_1)
    assert finished is not None and finished.status is OperationStatus.SUCCEEDED
    leaked.run(report_stage, "embedding")
    assert store.get(WS, OP_1) == finished


def test_async_track_binds_and_cleans_up(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    async def scenario() -> None:
        async with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
            await asyncio.sleep(0)
            report_stage("routing")
            assert has_active_operation()
        assert not has_active_operation()

    asyncio.run(scenario())
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None
    assert snapshot.stage == "routing"
    assert snapshot.status is OperationStatus.SUCCEEDED


def test_async_failure_marks_failed_and_reraises(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    async def scenario() -> None:
        async with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
            raise LookupError("missing")

    with pytest.raises(LookupError):
        asyncio.run(scenario())
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None and snapshot.status is OperationStatus.FAILED


def test_task_created_inside_operation_cannot_update_after_terminal(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    async def scenario() -> asyncio.Task[None]:
        release = asyncio.Event()

        async def late_writer() -> None:
            await release.wait()
            report_stage("generating")

        async with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
            task = asyncio.create_task(late_writer())
        finished = store.get(WS, OP_1)
        release.set()
        await task
        assert store.get(WS, OP_1) == finished
        return task

    asyncio.run(scenario())


def test_concurrent_async_tasks_have_independent_bindings(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    async def one(op: str, stage: str) -> None:
        async with lifecycle.track(ALICE, kind="chat_turn", operation_id=op):
            for _ in range(5):
                await asyncio.sleep(0)
                report_stage(stage)

    async def scenario() -> None:
        await asyncio.gather(one(OP_1, "routing"), one(OP_2, "generating"))

    asyncio.run(scenario())
    first = store.get(WS, OP_1)
    second = store.get(WS, OP_2)
    assert first is not None and first.stage == "routing"
    assert second is not None and second.stage == "generating"


def test_cleanup_runs_even_when_finalization_raises(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken_finish(*args: object, **kwargs: object) -> bool:
        raise RuntimeError("ledger down")

    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        monkeypatch.setattr(store, "finish", broken_finish)
    assert not has_active_operation()
