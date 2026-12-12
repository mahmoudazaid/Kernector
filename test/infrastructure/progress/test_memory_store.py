"""In-memory ledger passes the shared store contract plus adapter specifics."""

from __future__ import annotations

import pytest

from domain.progress import OperationOwner, OperationProgressStore, Registered
from infrastructure.progress.memory_store import InMemoryOperationProgressStore
from test.infrastructure.progress.store_contract import (
    RETENTION,
    STALE,
    FakeClock,
    OperationProgressStoreContract,
)


class TestInMemoryOperationProgressStore(OperationProgressStoreContract):
    def make_store(
        self,
        *,
        clock: FakeClock,
        max_records: int = 1000,
        retention_seconds: int = RETENTION,
        stale_running_seconds: int = STALE,
    ) -> OperationProgressStore:
        return InMemoryOperationProgressStore(
            max_records=max_records,
            retention_seconds=retention_seconds,
            stale_running_seconds=stale_running_seconds,
            clock=clock,
        )


def _store(clock: FakeClock, **kwargs: object) -> InMemoryOperationProgressStore:
    params: dict[str, object] = {
        "max_records": 10,
        "retention_seconds": RETENTION,
        "stale_running_seconds": STALE,
        "clock": clock,
    }
    params.update(kwargs)
    return InMemoryOperationProgressStore(**params)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_records": 0},
        {"retention_seconds": 0},
        {"stale_running_seconds": -1},
    ],
)
def test_constructor_rejects_non_positive_limits(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        _store(FakeClock(), **kwargs)


def test_abandonment_reports_counter_event_without_identifiers() -> None:
    clock = FakeClock()
    events: list[tuple[str, int]] = []
    store = _store(clock, on_event=lambda name, count: events.append((name, count)))
    owner = OperationOwner(workspace_id="ws", principal_id="usr")
    store.register(owner, operation_id="11111111-1111-4111-8111-111111111111", kind="chat_turn", subject=None)
    store.register(owner, operation_id="22222222-2222-4222-8222-222222222222", kind="chat_turn", subject=None)
    clock.advance(STALE + 1)
    store.get("ws", "11111111-1111-4111-8111-111111111111")
    assert ("operation_abandoned", 2) in events


def test_event_hook_failure_never_breaks_store() -> None:
    clock = FakeClock()

    def boom(name: str, count: int) -> None:
        raise RuntimeError("logging down")

    store = _store(clock, on_event=boom)
    owner = OperationOwner(workspace_id="ws", principal_id="usr")
    store.register(owner, operation_id="11111111-1111-4111-8111-111111111111", kind="chat_turn", subject=None)
    clock.advance(STALE + 1)
    snapshot = store.get("ws", "11111111-1111-4111-8111-111111111111")
    assert snapshot is not None


def test_token_factory_is_used_for_each_registration() -> None:
    clock = FakeClock()
    tokens = iter(["tok-1", "tok-2"])
    store = _store(clock, token_factory=lambda: next(tokens))
    owner = OperationOwner(workspace_id="ws", principal_id="usr")
    first = store.register(owner, operation_id="11111111-1111-4111-8111-111111111111", kind="chat_turn", subject=None)
    second = store.register(owner, operation_id="22222222-2222-4222-8222-222222222222", kind="chat_turn", subject=None)
    assert first == Registered("tok-1")
    assert second == Registered("tok-2")


def test_repr_hides_records() -> None:
    clock = FakeClock()
    store = _store(clock, token_factory=lambda: "secret-token-value")
    owner = OperationOwner(workspace_id="ws", principal_id="usr")
    store.register(owner, operation_id="11111111-1111-4111-8111-111111111111", kind="chat_turn", subject=None)
    assert "secret-token-value" not in repr(store)
