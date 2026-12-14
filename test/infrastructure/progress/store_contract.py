"""Shared ``OperationProgressStore`` contract (ADR 0019 §5, §9, §10).

Every production adapter (the in-memory ledger today, a shared store later)
must pass this suite. Subclasses implement :meth:`make_store`.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from domain.progress import (
    OperationCounts,
    OperationOwner,
    OperationProgressStore,
    OperationStatus,
    Registered,
    Rejected,
    RegistrationRejection,
)

WS_A = "ws_a"
WS_B = "ws_b"
ALICE = OperationOwner(workspace_id=WS_A, principal_id="usr_alice")
BOB = OperationOwner(workspace_id=WS_A, principal_id="usr_bob")
CAROL_B = OperationOwner(workspace_id=WS_B, principal_id="usr_carol")
OP_1 = "11111111-1111-4111-8111-111111111111"
OP_2 = "22222222-2222-4222-8222-222222222222"
OP_3 = "33333333-3333-4333-8333-333333333333"
OP_4 = "44444444-4444-4444-8444-444444444444"

RETENTION = 900
STALE = 7200


class FakeClock:
    """Manually advanced UTC clock."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)


StoreFactory = Callable[..., OperationProgressStore]


def _token(result: object) -> str:
    assert isinstance(result, Registered), result
    return result.update_token


class OperationProgressStoreContract:
    """Behaviour every ``OperationProgressStore`` adapter must provide."""

    def make_store(
        self,
        *,
        clock: FakeClock,
        max_records: int = 1000,
        retention_seconds: int = RETENTION,
        stale_running_seconds: int = STALE,
    ) -> OperationProgressStore:
        raise NotImplementedError

    @pytest.fixture
    def clock(self) -> FakeClock:
        return FakeClock()

    @pytest.fixture
    def store(self, clock: FakeClock) -> OperationProgressStore:
        return self.make_store(clock=clock)

    # --- registration -----------------------------------------------------

    def test_register_creates_running_record(
        self, store: OperationProgressStore, clock: FakeClock
    ) -> None:
        result = store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject="github")
        assert _token(result)
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None
        assert snapshot.workspace_id == WS_A
        assert snapshot.operation_id == OP_1
        assert snapshot.principal_id == "usr_alice"
        assert snapshot.kind == "connector_sync"
        assert snapshot.subject == "github"
        assert snapshot.status is OperationStatus.RUNNING
        assert snapshot.stage is None
        assert snapshot.counts is None
        assert snapshot.error_code is None
        assert snapshot.sequence == 1
        assert snapshot.started_at == clock.now
        assert snapshot.updated_at == clock.now
        assert snapshot.completed_at is None

    def test_snapshot_never_carries_update_token(
        self, store: OperationProgressStore
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None
        assert not hasattr(snapshot, "update_token")
        assert token not in repr(snapshot)

    def test_each_registration_issues_distinct_token(
        self, store: OperationProgressStore
    ) -> None:
        first = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        second = _token(store.register(ALICE, operation_id=OP_2, kind="chat_turn", subject=None))
        assert first != second

    def test_duplicate_id_in_same_workspace_is_rejected_unchanged(
        self, store: OperationProgressStore
    ) -> None:
        _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject="github"))
        before = store.get(WS_A, OP_1)
        result = store.register(BOB, operation_id=OP_1, kind="chat_turn", subject=None)
        assert result == Rejected(RegistrationRejection.DUPLICATE)
        assert store.get(WS_A, OP_1) == before

    def test_duplicate_id_of_finished_record_is_rejected(
        self, store: OperationProgressStore
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        assert store.finish(WS_A, OP_1, update_token=token, status=OperationStatus.SUCCEEDED)
        result = store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None)
        assert result == Rejected(RegistrationRejection.DUPLICATE)

    def test_same_id_in_other_workspace_is_independent(
        self, store: OperationProgressStore
    ) -> None:
        token_a = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        token_b = _token(store.register(CAROL_B, operation_id=OP_1, kind="connector_sync", subject="jira"))
        assert store.update(WS_A, OP_1, update_token=token_a, stage="routing")
        snapshot_b = store.get(WS_B, OP_1)
        assert snapshot_b is not None
        assert snapshot_b.stage is None
        assert snapshot_b.principal_id == "usr_carol"
        assert not store.update(WS_B, OP_1, update_token=token_a, stage="listing")
        assert store.update(WS_B, OP_1, update_token=token_b, stage="listing")

    def test_unknown_record_is_none(self, store: OperationProgressStore) -> None:
        assert store.get(WS_A, OP_1) is None

    # --- updates & tokens -----------------------------------------------------

    def test_update_requires_matching_token(
        self, store: OperationProgressStore, clock: FakeClock
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject=None))
        clock.advance(5)
        assert not store.update(WS_A, OP_1, update_token="forged", stage="listing")
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None and snapshot.sequence == 1 and snapshot.stage is None
        assert store.update(WS_A, OP_1, update_token=token, stage="listing")
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None
        assert snapshot.stage == "listing"
        assert snapshot.sequence == 2
        assert snapshot.updated_at == clock.now

    def test_update_unknown_record_is_rejected(
        self, store: OperationProgressStore
    ) -> None:
        assert not store.update(WS_A, OP_1, update_token="any", stage="listing")

    def test_counts_can_reset_while_sequence_stays_monotonic(
        self, store: OperationProgressStore
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject=None))
        store.update(WS_A, OP_1, update_token=token, stage="syncing_document", counts=OperationCounts(5, 10))
        store.update(WS_A, OP_1, update_token=token, stage="listing", counts=OperationCounts(0, None))
        store.update(WS_A, OP_1, update_token=token, stage="syncing_document", counts=OperationCounts(0, 3))
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None
        assert snapshot.counts == OperationCounts(0, 3)
        assert snapshot.sequence == 4

    def test_stage_only_update_keeps_counts(
        self, store: OperationProgressStore
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject=None))
        store.update(WS_A, OP_1, update_token=token, stage="syncing_document", counts=OperationCounts(1, 4))
        store.update(WS_A, OP_1, update_token=token, stage="embedding")
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None
        assert snapshot.stage == "embedding"
        assert snapshot.counts == OperationCounts(1, 4)

    # --- terminal immutability -------------------------------------------------

    @pytest.mark.parametrize(
        "status",
        [
            OperationStatus.SUCCEEDED,
            OperationStatus.FAILED,
            OperationStatus.CANCELLED,
            OperationStatus.AWAITING_INPUT,
        ],
    )
    def test_terminal_statuses_are_immutable(
        self, store: OperationProgressStore, clock: FakeClock, status: OperationStatus
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        clock.advance(2)
        assert store.finish(WS_A, OP_1, update_token=token, status=status)
        finished = store.get(WS_A, OP_1)
        assert finished is not None
        assert finished.status is status
        assert finished.completed_at == clock.now
        assert finished.sequence == 2
        clock.advance(1)
        assert not store.update(WS_A, OP_1, update_token=token, stage="generating")
        assert not store.finish(WS_A, OP_1, update_token=token, status=OperationStatus.SUCCEEDED)
        assert store.get(WS_A, OP_1) == finished

    def test_finish_records_stage_and_error_code(
        self, store: OperationProgressStore
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        assert store.finish(
            WS_A,
            OP_1,
            update_token=token,
            status=OperationStatus.CANCELLED,
            error_code="approval_rejected",
        )
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None
        assert snapshot.error_code == "approval_rejected"
        token_2 = _token(store.register(ALICE, operation_id=OP_2, kind="chat_turn", subject=None))
        assert store.finish(
            WS_A,
            OP_2,
            update_token=token_2,
            status=OperationStatus.AWAITING_INPUT,
            stage="awaiting_approval",
        )
        paused = store.get(WS_A, OP_2)
        assert paused is not None
        assert paused.stage == "awaiting_approval"

    def test_finish_to_running_is_rejected(
        self, store: OperationProgressStore
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        assert not store.finish(WS_A, OP_1, update_token=token, status=OperationStatus.RUNNING)
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None and snapshot.sequence == 1

    def test_finish_requires_matching_token(
        self, store: OperationProgressStore
    ) -> None:
        _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        assert not store.finish(WS_A, OP_1, update_token="forged", status=OperationStatus.SUCCEEDED)
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None and snapshot.status is OperationStatus.RUNNING

    # --- retention & reuse -----------------------------------------------------

    def test_finished_record_expires_after_retention(
        self, store: OperationProgressStore, clock: FakeClock
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        store.finish(WS_A, OP_1, update_token=token, status=OperationStatus.SUCCEEDED)
        clock.advance(RETENTION - 1)
        assert store.get(WS_A, OP_1) is not None
        clock.advance(2)
        assert store.get(WS_A, OP_1) is None

    def test_reuse_after_expiry_issues_new_token_and_blocks_stale_writer(
        self, store: OperationProgressStore, clock: FakeClock
    ) -> None:
        old = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        store.finish(WS_A, OP_1, update_token=old, status=OperationStatus.SUCCEEDED)
        clock.advance(RETENTION + 1)
        new = _token(store.register(BOB, operation_id=OP_1, kind="connector_sync", subject=None))
        assert new != old
        assert not store.update(WS_A, OP_1, update_token=old, stage="listing")
        assert not store.finish(WS_A, OP_1, update_token=old, status=OperationStatus.FAILED)
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None
        assert snapshot.principal_id == "usr_bob"
        assert snapshot.status is OperationStatus.RUNNING
        assert snapshot.sequence == 1

    def test_running_record_does_not_expire_by_retention(
        self, store: OperationProgressStore, clock: FakeClock
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject=None))
        for _ in range(4):
            clock.advance(RETENTION + 10)
            assert store.update(WS_A, OP_1, update_token=token, stage="syncing_document")
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None and snapshot.status is OperationStatus.RUNNING

    # --- stale running abandonment ---------------------------------------------

    def test_heartbeat_renews_running_record(
        self, store: OperationProgressStore, clock: FakeClock
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject=None))
        for _ in range(5):
            clock.advance(STALE - 1)
            assert store.update(WS_A, OP_1, update_token=token, stage="embedding")
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None and snapshot.status is OperationStatus.RUNNING

    def test_silence_at_threshold_is_not_yet_stale(
        self, store: OperationProgressStore, clock: FakeClock
    ) -> None:
        _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject=None))
        clock.advance(STALE)
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None and snapshot.status is OperationStatus.RUNNING

    def test_silent_running_record_is_abandoned_progress_only(
        self, store: OperationProgressStore, clock: FakeClock
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject=None))
        store.update(WS_A, OP_1, update_token=token, stage="embedding")
        clock.advance(STALE + 1)
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None
        assert snapshot.status is OperationStatus.FAILED
        assert snapshot.error_code == "operation_abandoned"
        assert snapshot.completed_at == clock.now
        assert snapshot.sequence == 3
        assert snapshot.stage == "embedding"
        # Late writer (the still-running business call) cannot revive it.
        assert not store.update(WS_A, OP_1, update_token=token, stage="indexing")
        assert not store.finish(WS_A, OP_1, update_token=token, status=OperationStatus.SUCCEEDED)

    def test_abandoned_record_follows_retention(
        self, store: OperationProgressStore, clock: FakeClock
    ) -> None:
        _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject=None))
        clock.advance(STALE + 1)
        assert store.get(WS_A, OP_1) is not None
        clock.advance(RETENTION + 1)
        assert store.get(WS_A, OP_1) is None

    # --- capacity & eviction ----------------------------------------------------

    def test_capacity_one_refuses_new_record_while_running(
        self, clock: FakeClock
    ) -> None:
        store = self.make_store(clock=clock, max_records=1)
        token = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        assert store.register(ALICE, operation_id=OP_2, kind="chat_turn", subject=None) == Rejected(
            RegistrationRejection.CAPACITY
        )
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None and snapshot.status is OperationStatus.RUNNING
        assert store.update(WS_A, OP_1, update_token=token, stage="routing")

    def test_capacity_one_evicts_finished_record(self, clock: FakeClock) -> None:
        store = self.make_store(clock=clock, max_records=1)
        token = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        store.finish(WS_A, OP_1, update_token=token, status=OperationStatus.SUCCEEDED)
        _token(store.register(ALICE, operation_id=OP_2, kind="chat_turn", subject=None))
        assert store.get(WS_A, OP_1) is None
        assert store.get(WS_A, OP_2) is not None

    def test_eviction_prefers_starting_owners_oldest_finished_record(
        self, clock: FakeClock
    ) -> None:
        store = self.make_store(clock=clock, max_records=3)
        bob = _token(store.register(BOB, operation_id=OP_1, kind="chat_turn", subject=None))
        store.finish(WS_A, OP_1, update_token=bob, status=OperationStatus.SUCCEEDED)
        clock.advance(1)
        alice = _token(store.register(ALICE, operation_id=OP_2, kind="chat_turn", subject=None))
        store.finish(WS_A, OP_2, update_token=alice, status=OperationStatus.SUCCEEDED)
        clock.advance(1)
        _token(store.register(ALICE, operation_id=OP_3, kind="chat_turn", subject=None))
        clock.advance(1)
        _token(store.register(ALICE, operation_id=OP_4, kind="chat_turn", subject=None))
        assert store.get(WS_A, OP_2) is None  # Alice's own finished record
        assert store.get(WS_A, OP_1) is not None  # Bob's older record survives
        assert store.get(WS_A, OP_3) is not None  # running never evicted

    def test_eviction_falls_back_to_oldest_finished_in_workspace(
        self, clock: FakeClock
    ) -> None:
        store = self.make_store(clock=clock, max_records=2)
        bob = _token(store.register(BOB, operation_id=OP_1, kind="chat_turn", subject=None))
        store.finish(WS_A, OP_1, update_token=bob, status=OperationStatus.FAILED)
        clock.advance(1)
        _token(store.register(BOB, operation_id=OP_2, kind="chat_turn", subject=None))
        clock.advance(1)
        _token(store.register(ALICE, operation_id=OP_3, kind="chat_turn", subject=None))
        assert store.get(WS_A, OP_1) is None
        assert store.get(WS_A, OP_2) is not None
        assert store.get(WS_A, OP_3) is not None

    def test_eviction_never_crosses_workspaces(self, clock: FakeClock) -> None:
        store = self.make_store(clock=clock, max_records=2)
        token = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        store.finish(WS_A, OP_1, update_token=token, status=OperationStatus.SUCCEEDED)
        _token(store.register(CAROL_B, operation_id=OP_2, kind="chat_turn", subject=None))
        result = store.register(CAROL_B, operation_id=OP_3, kind="chat_turn", subject=None)
        assert result == Rejected(RegistrationRejection.CAPACITY)
        assert store.get(WS_A, OP_1) is not None

    def test_stale_running_is_abandoned_then_evictable(self, clock: FakeClock) -> None:
        store = self.make_store(clock=clock, max_records=1)
        _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject=None))
        clock.advance(STALE + 1)
        _token(store.register(BOB, operation_id=OP_2, kind="chat_turn", subject=None))
        assert store.get(WS_A, OP_1) is None
        assert store.get(WS_A, OP_2) is not None

    def test_reuse_after_eviction_blocks_stale_writer(self, clock: FakeClock) -> None:
        store = self.make_store(clock=clock, max_records=1)
        old = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        store.finish(WS_A, OP_1, update_token=old, status=OperationStatus.SUCCEEDED)
        middle = _token(store.register(ALICE, operation_id=OP_2, kind="chat_turn", subject=None))
        assert store.get(WS_A, OP_1) is None
        store.finish(WS_A, OP_2, update_token=middle, status=OperationStatus.SUCCEEDED)
        new = _token(store.register(BOB, operation_id=OP_1, kind="chat_turn", subject=None))
        assert new != old
        assert not store.update(WS_A, OP_1, update_token=old, stage="routing")
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None
        assert snapshot.principal_id == "usr_bob"
        assert snapshot.sequence == 1

    def test_expired_records_free_capacity(self, clock: FakeClock) -> None:
        store = self.make_store(clock=clock, max_records=1)
        token = _token(store.register(ALICE, operation_id=OP_1, kind="chat_turn", subject=None))
        store.finish(WS_A, OP_1, update_token=token, status=OperationStatus.SUCCEEDED)
        clock.advance(RETENTION + 1)
        _token(store.register(CAROL_B, operation_id=OP_2, kind="chat_turn", subject=None))
        assert store.get(WS_B, OP_2) is not None

    # --- thread safety ------------------------------------------------------------

    def test_concurrent_create_if_absent_registers_once(
        self, store: OperationProgressStore
    ) -> None:
        results: list[object] = []
        lock = threading.Lock()
        barrier = threading.Barrier(16)

        def worker(index: int) -> None:
            owner = OperationOwner(workspace_id=WS_A, principal_id=f"usr_{index}")
            barrier.wait()
            outcome = store.register(owner, operation_id=OP_1, kind="chat_turn", subject=None)
            with lock:
                results.append(outcome)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        registered = [r for r in results if isinstance(r, Registered)]
        assert len(registered) == 1
        assert results.count(Rejected(RegistrationRejection.DUPLICATE)) == 15

    def test_concurrent_updates_keep_sequence_consistent(
        self, store: OperationProgressStore
    ) -> None:
        token = _token(store.register(ALICE, operation_id=OP_1, kind="connector_sync", subject=None))
        barrier = threading.Barrier(8)

        def worker() -> None:
            barrier.wait()
            for _ in range(25):
                assert store.update(WS_A, OP_1, update_token=token, stage="syncing_document")

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        snapshot = store.get(WS_A, OP_1)
        assert snapshot is not None
        assert snapshot.sequence == 1 + 8 * 25
