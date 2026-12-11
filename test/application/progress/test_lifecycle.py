"""Lifecycle registration, outcome mapping, nesting, and untracked paths (ADR 0019 §3, §5)."""

from __future__ import annotations

import threading

import pytest

from application.errors import GitHubNotConnectedError
from application.progress.lifecycle import OperationLifecycle
from application.progress.reporting import (
    has_active_operation,
    mark_awaiting_input,
    mark_cancelled,
    report_stage,
)
from domain.errors import ConnectorRateLimitError, ProviderAuthError
from domain.progress import OperationCounts, OperationOwner, OperationStatus
from infrastructure.progress.memory_store import InMemoryOperationProgressStore
from test.application.progress.conftest import ALICE, BOB, OP_1, OP_2, OP_3, WS
from test.infrastructure.progress.store_contract import FakeClock


def test_successful_call_registers_reports_and_succeeds(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    clock: FakeClock,
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1, subject="github"):
        running = store.get(WS, OP_1)
        assert running is not None and running.status is OperationStatus.RUNNING
        assert running.subject == "github"
        clock.advance(3)
        report_stage("listing")
        report_stage("syncing_document", processed=1, total=3)
        result = "done"
    assert result == "done"
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None
    assert snapshot.status is OperationStatus.SUCCEEDED
    assert snapshot.stage == "syncing_document"
    assert snapshot.counts == OperationCounts(1, 3)
    assert snapshot.completed_at == clock.now
    assert snapshot.sequence == 4


def test_uppercase_header_id_is_stored_lowercase(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1.upper()):
        pass
    assert store.get(WS, OP_1) is not None


def test_raised_error_marks_failed_and_reraises_same_exception(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    error = ConnectorRateLimitError("slow down")
    with pytest.raises(ConnectorRateLimitError) as caught:
        with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
            raise error
    assert caught.value is error
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None
    assert snapshot.status is OperationStatus.FAILED
    assert snapshot.error_code == "rate_limited"


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ProviderAuthError("x"), "auth_failed"),
        (GitHubNotConnectedError("x"), "not_configured"),
        (ValueError("x"), "operation_failed"),
        (RuntimeError("x"), "operation_failed"),
    ],
)
def test_failure_codes_are_safe_taxonomy_words(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    error: Exception,
    code: str,
) -> None:
    with pytest.raises(type(error)):
        with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
            raise error
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None and snapshot.error_code == code


def test_hitl_pause_ends_as_awaiting_input_terminal(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        report_stage("routing")
        mark_awaiting_input()
        paused = store.get(WS, OP_1)
        assert paused is not None
        assert paused.status is OperationStatus.AWAITING_INPUT
        assert paused.stage == "awaiting_approval"
        assert paused.completed_at is not None
        report_stage("generating")  # ignored: terminal
    snapshot = store.get(WS, OP_1)
    assert snapshot == paused


def test_approval_rejection_ends_as_cancelled(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        mark_cancelled(error_code="approval_rejected")
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None
    assert snapshot.status is OperationStatus.CANCELLED
    assert snapshot.error_code == "approval_rejected"


def test_cancel_with_unsafe_code_is_ignored(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        mark_cancelled(error_code="Secret Provider Body")
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None
    assert snapshot.status is OperationStatus.SUCCEEDED
    assert snapshot.error_code is None


def test_missing_id_runs_untracked(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=None):
        report_stage("routing")
        mark_awaiting_input()
        value = 7
    assert value == 7
    assert repr(store).endswith("records=0)")


@pytest.mark.parametrize("raw", ["not-a-uuid", "", "11111111-1111-1111-8111-111111111111"])
def test_invalid_id_runs_untracked(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore, raw: str
) -> None:
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=raw):
        report_stage("routing")
    assert repr(store).endswith("records=0)")


@pytest.mark.parametrize(
    "owner",
    [
        None,
        OperationOwner(workspace_id="", principal_id="usr"),
        OperationOwner(workspace_id="ws", principal_id="  "),
    ],
)
def test_owner_without_workspace_or_principal_is_untracked(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    owner: OperationOwner | None,
) -> None:
    with lifecycle.track(owner, kind="chat_turn", operation_id=OP_1):
        report_stage("routing")
    assert repr(store).endswith("records=0)")


@pytest.mark.parametrize("kind", ["unknown_kind", "Bad-Kind", "", "x" * 49])
def test_unregistered_or_malformed_kind_is_untracked(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore, kind: str
) -> None:
    with lifecycle.track(ALICE, kind=kind, operation_id=OP_1):
        pass
    assert store.get(WS, OP_1) is None


def test_duplicate_id_is_untracked_and_never_touches_first_record(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        report_stage("listing")
    first = store.get(WS, OP_1)
    with lifecycle.track(BOB, kind="connector_sync", operation_id=OP_1):
        report_stage("embedding")
    with pytest.raises(RuntimeError):
        with lifecycle.track(BOB, kind="connector_sync", operation_id=OP_1):
            raise RuntimeError("boom")
    assert store.get(WS, OP_1) == first


def test_overlong_or_non_string_subject_is_dropped(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1, subject="s" * 257):
        pass
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_2, subject=12):  # type: ignore[arg-type]
        pass
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_3, subject="s" * 256):
        pass
    first = store.get(WS, OP_1)
    second = store.get(WS, OP_2)
    third = store.get(WS, OP_3)
    assert first is not None and first.subject is None
    assert second is not None and second.subject is None
    assert third is not None and third.subject == "s" * 256


@pytest.mark.parametrize("stage", ["Listing", "unknown_stage", "", "a" * 49, "awaiting approval"])
def test_invalid_or_unregistered_stage_is_ignored(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore, stage: str
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        report_stage("listing")
        report_stage(stage)
        mid = store.get(WS, OP_1)
        assert mid is not None and mid.stage == "listing" and mid.sequence == 2


def test_stage_of_other_kind_is_ignored(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        report_stage("running_tool")
        mid = store.get(WS, OP_1)
        assert mid is not None and mid.stage is None


@pytest.mark.parametrize(
    ("processed", "total"),
    [(-1, 3), (True, 3), (1, -2), ("1", 3)],
)
def test_invalid_counts_are_ignored(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    processed: object,
    total: object,
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        report_stage("syncing_document", processed=processed, total=total)  # type: ignore[arg-type]
        mid = store.get(WS, OP_1)
        assert mid is not None and mid.counts is None and mid.sequence == 1


def test_nested_track_attaches_to_active_operation(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_2):
            report_stage("listing")
        still = store.get(WS, OP_1)
        assert still is not None and still.status is OperationStatus.RUNNING
        assert still.stage == "listing"
        report_stage("finalizing")
    assert store.get(WS, OP_2) is None
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None and snapshot.status is OperationStatus.SUCCEEDED


def test_nested_failure_caught_by_outer_does_not_end_operation(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        try:
            with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
                raise RuntimeError("token rejected")
        except RuntimeError:
            pass
        mid = store.get(WS, OP_1)
        assert mid is not None and mid.status is OperationStatus.RUNNING
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None and snapshot.status is OperationStatus.SUCCEEDED


def test_nested_track_inside_untracked_outer_registers_nothing(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id="bad"):
        with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
            report_stage("listing")
    assert store.get(WS, OP_1) is None


def test_token_refresh_reentry_resets_counts_in_one_operation(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    sequences: list[int] = []

    def run_pipeline(total: int) -> None:
        report_stage("listing", processed=0)
        for index in range(total):
            report_stage("syncing_document", processed=index, total=total)
            snapshot = store.get(WS, OP_1)
            assert snapshot is not None
            sequences.append(snapshot.sequence)

    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        run_pipeline(3)
        run_pipeline(2)  # retried after refreshing a rejected token
        snapshot = store.get(WS, OP_1)
        assert snapshot is not None
        assert snapshot.counts == OperationCounts(1, 2)
    assert sequences == sorted(sequences)
    assert len(set(sequences)) == len(sequences)


def test_context_is_cleared_after_every_exit_path(
    lifecycle: OperationLifecycle,
) -> None:
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        assert has_active_operation()
    assert not has_active_operation()
    with pytest.raises(KeyError):
        with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_2):
            raise KeyError("x")
    assert not has_active_operation()
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_3):
        mark_awaiting_input()
    assert not has_active_operation()
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=None):
        assert not has_active_operation()
    assert not has_active_operation()


def test_report_outside_any_operation_is_noop(store: InMemoryOperationProgressStore) -> None:
    report_stage("listing", processed=1, total=2)
    mark_awaiting_input()
    mark_cancelled(error_code="approval_rejected")
    assert repr(store).endswith("records=0)")


def test_concurrent_operations_stay_independent(
    lifecycle: OperationLifecycle, store: InMemoryOperationProgressStore
) -> None:
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def worker(owner: OperationOwner, op: str, stage: str, total: int) -> None:
        try:
            with lifecycle.track(owner, kind="connector_sync", operation_id=op):
                barrier.wait()
                for index in range(20):
                    report_stage(stage, processed=index, total=total)
                barrier.wait()
        except BaseException as error:  # pragma: no cover - surfaced below
            errors.append(error)

    first = threading.Thread(target=worker, args=(ALICE, OP_1, "listing", 100))
    second = threading.Thread(target=worker, args=(BOB, OP_2, "embedding", 200))
    first.start()
    second.start()
    first.join()
    second.join()
    assert not errors
    one = store.get(WS, OP_1)
    two = store.get(WS, OP_2)
    assert one is not None and two is not None
    assert one.stage == "listing" and one.counts == OperationCounts(19, 100)
    assert two.stage == "embedding" and two.counts == OperationCounts(19, 200)
    assert one.principal_id == "usr_alice" and two.principal_id == "usr_bob"
