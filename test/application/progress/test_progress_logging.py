"""Allowlisted progress diagnostics; never ids, subjects, or update tokens (ADR 0019 §8, §9)."""

from __future__ import annotations

import contextvars
import logging

import pytest

from application import observability
from application.progress.lifecycle import OperationLifecycle
from application.progress.reporting import report_stage
from application.progress.vocabulary import ProgressVocabularyRegistry
from infrastructure.progress.memory_store import InMemoryOperationProgressStore
from test.application.progress.conftest import ALICE, BOB, OP_1, OP_2, OP_3
from test.infrastructure.progress.store_contract import FakeClock
from test.log_record import flatten_log_record, operation_payload, operation_records

_SECRET_TOKEN = "tok-SECRET-0123456789"


def _outcomes(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        operation_payload(record)["outcome"]
        for record in operation_records(caplog.records, operation="operation_progress")
    ]


def _all_text(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(flatten_log_record(record) for record in caplog.records)


@pytest.fixture
def secret_store(clock: FakeClock) -> InMemoryOperationProgressStore:
    return InMemoryOperationProgressStore(
        max_records=100,
        retention_seconds=900,
        stale_running_seconds=7200,
        clock=clock,
        token_factory=lambda: _SECRET_TOKEN,
    )


def test_untracked_reasons_are_logged_without_values(
    lifecycle: OperationLifecycle, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    raw = "not-a-uuid-SENSITIVE"
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=raw, subject="SUBJECT-X"):
        pass
    with lifecycle.track(None, kind="chat_turn", operation_id=OP_1):
        pass
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_2):
        pass
    with lifecycle.track(BOB, kind="chat_turn", operation_id=OP_2, subject="SUBJECT-Y"):
        pass
    outcomes = _outcomes(caplog)
    assert "untracked_invalid_id" in outcomes
    assert "untracked_no_owner" in outcomes
    assert "untracked_duplicate_id" in outcomes
    text = _all_text(caplog)
    for forbidden in (raw, OP_1, OP_2, "SUBJECT-X", "SUBJECT-Y", "usr_alice", "usr_bob"):
        assert forbidden not in text


def test_missing_id_is_not_logged_as_invalid(
    lifecycle: OperationLifecycle, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=None):
        pass
    assert "untracked_invalid_id" not in _outcomes(caplog)


def test_update_token_never_reaches_logs(
    secret_store: InMemoryOperationProgressStore,
    vocabulary: ProgressVocabularyRegistry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    lifecycle = OperationLifecycle(secret_store, vocabulary)
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        report_stage("routing")
        report_stage("not_registered")
    with pytest.raises(RuntimeError):
        with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_2):
            raise RuntimeError(_SECRET_TOKEN)
    assert caplog.records
    assert _SECRET_TOKEN not in _all_text(caplog)


def test_stage_ignored_is_logged_with_safe_fields(
    lifecycle: OperationLifecycle, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        report_stage("Totally Not A Stage\ninjected")
    records = operation_records(caplog.records, operation="operation_progress")
    ignored = [operation_payload(r) for r in records if operation_payload(r)["outcome"] == "progress_stage_ignored"]
    assert ignored
    assert ignored[0].get("progress_kind") == "chat_turn"
    assert "stage" not in ignored[0]
    assert "injected" not in _all_text(caplog)


def test_capacity_warning_is_rate_limited_and_recovery_logged(
    vocabulary: ProgressVocabularyRegistry,
    clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    store = InMemoryOperationProgressStore(
        max_records=1, retention_seconds=900, stale_running_seconds=7200, clock=clock
    )
    now = [100.0]
    lifecycle = OperationLifecycle(
        store, vocabulary, monotonic=lambda: now[0], capacity_log_interval_seconds=60.0
    )
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_1):
        # Independent concurrent requests each start from an empty context.
        for advance in (0.0, 10.0, 70.0):
            now[0] += advance
            contextvars.Context().run(_independent_track, lifecycle)
    with lifecycle.track(ALICE, kind="chat_turn", operation_id=OP_3):
        pass
    capacity = [
        r for r in operation_records(caplog.records, operation="operation_progress")
        if operation_payload(r)["outcome"] == "untracked_capacity"
    ]
    assert len(capacity) == 2
    assert all(r.levelno == logging.WARNING for r in capacity)
    assert _outcomes(caplog).count("capacity_recovered") == 1


def _independent_track(lifecycle: OperationLifecycle) -> None:
    with lifecycle.track(BOB, kind="chat_turn", operation_id=OP_2):
        pass


def test_log_operation_drops_progress_identifiers() -> None:
    logger = logging.getLogger("test.progress.allowlist")
    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Capture()
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        observability.log_operation(
            logger,
            operation="operation_progress",
            outcome="registered",
            progress_kind="connector_sync",
            update_token=_SECRET_TOKEN,
            operation_id=OP_1,
            subject="github",
            progress_error_code="rate_limited",
            progress_status="failed",
        )
    finally:
        logger.removeHandler(handler)
    payload = operation_payload(records[0])
    assert payload["progress_kind"] == "connector_sync"
    assert payload["progress_error_code"] == "rate_limited"
    assert payload["progress_status"] == "failed"
    assert "update_token" not in payload
    assert "operation_id" not in payload
    assert "subject" not in payload
