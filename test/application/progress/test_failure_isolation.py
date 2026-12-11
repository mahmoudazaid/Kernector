"""Progress failures never change a business result (ADR 0019 §8)."""

from __future__ import annotations

import logging

import pytest

import application.progress.lifecycle as lifecycle_module
from application.progress.lifecycle import OperationLifecycle
from application.progress.reporting import (
    has_active_operation,
    mark_awaiting_input,
    mark_cancelled,
    report_stage,
)
from application.progress.vocabulary import ProgressVocabularyRegistry
from domain.progress import OperationStatus
from infrastructure.progress.memory_store import InMemoryOperationProgressStore
from test.application.progress.conftest import ALICE, OP_1, WS
from test.log_record import operation_payload, operation_records


class _Broken:
    def __getattr__(self, name: str) -> object:
        def fail(*args: object, **kwargs: object) -> object:
            raise RuntimeError(f"{name} unavailable")

        return fail


def test_register_failure_runs_business_untracked(
    vocabulary: ProgressVocabularyRegistry, caplog: pytest.LogCaptureFixture
) -> None:
    lifecycle = OperationLifecycle(_Broken(), vocabulary)  # type: ignore[arg-type]
    caplog.set_level(logging.DEBUG)
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        report_stage("routing")
        mark_awaiting_input()
        value = "business"
    assert value == "business"
    outcomes = [
        operation_payload(record)["outcome"]
        for record in operation_records(caplog.records, operation="operation_progress")
    ]
    assert "progress_write_failed" in outcomes


def test_update_failure_is_swallowed(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*args: object, **kwargs: object) -> bool:
        raise RuntimeError("ledger down")

    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        monkeypatch.setattr(store, "update", broken)
        report_stage("routing")
        monkeypatch.undo()
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None and snapshot.status is OperationStatus.SUCCEEDED


def test_finish_failure_does_not_replace_business_exception(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*args: object, **kwargs: object) -> bool:
        raise RuntimeError("ledger down")

    original = ValueError("business failure")
    with pytest.raises(ValueError) as caught:
        with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
            monkeypatch.setattr(store, "finish", broken)
            raise original
    assert caught.value is original
    assert not has_active_operation()


def test_mark_helpers_swallow_finish_failure(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*args: object, **kwargs: object) -> bool:
        raise RuntimeError("ledger down")

    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        monkeypatch.setattr(store, "finish", broken)
        mark_awaiting_input()
        mark_cancelled(error_code="approval_rejected")
        value = 1
    assert value == 1


def test_vocabulary_failure_ignores_stage(
    store: InMemoryOperationProgressStore,
) -> None:
    class _FlakyVocabulary(ProgressVocabularyRegistry):
        def allows(self, kind: str, stage: str) -> bool:
            raise RuntimeError("vocabulary down")

    vocabulary = _FlakyVocabulary()
    vocabulary.register("chat_turn", ("routing",))
    lifecycle = OperationLifecycle(store, vocabulary)
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        report_stage("routing")
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None
    assert snapshot.stage is None
    assert snapshot.status is OperationStatus.SUCCEEDED


def test_kind_lookup_failure_runs_untracked(
    store: InMemoryOperationProgressStore,
) -> None:
    class _FlakyVocabulary(ProgressVocabularyRegistry):
        def has_kind(self, kind: str) -> bool:
            raise RuntimeError("vocabulary down")

    lifecycle = OperationLifecycle(store, _FlakyVocabulary())
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        value = 3
    assert value == 3
    assert store.get(WS, OP_1) is None


def test_failure_code_mapping_error_still_finalizes_failed(
    store: InMemoryOperationProgressStore, vocabulary: ProgressVocabularyRegistry
) -> None:
    def broken_classifier(error: BaseException) -> str:
        raise RuntimeError("classifier down")

    lifecycle = OperationLifecycle(store, vocabulary, classify_failure=broken_classifier)
    original = KeyError("x")
    with pytest.raises(KeyError) as caught:
        with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
            raise original
    assert caught.value is original
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None
    assert snapshot.status is OperationStatus.FAILED
    assert snapshot.error_code == "operation_failed"


def test_unsafe_classifier_output_is_replaced(
    store: InMemoryOperationProgressStore, vocabulary: ProgressVocabularyRegistry
) -> None:
    lifecycle = OperationLifecycle(
        store, vocabulary, classify_failure=lambda error: "raw provider body"
    )
    with pytest.raises(RuntimeError):
        with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
            raise RuntimeError("x")
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None and snapshot.error_code == "operation_failed"


def test_logging_failure_never_breaks_business(
    lifecycle: OperationLifecycle, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_log(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(lifecycle_module, "log_operation", broken_log)
    with lifecycle.track(ALICE, kind="chat_turn", operation_id="invalid"):
        value = "ok"
    assert value == "ok"
    with pytest.raises(ZeroDivisionError):
        with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
            raise ZeroDivisionError


def test_track_never_suppresses_exceptions(lifecycle: OperationLifecycle) -> None:
    handle = lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1)
    handle.__enter__()
    assert handle.__exit__(RuntimeError, RuntimeError("x"), None) is False
