"""GetOperationProgress: membership first, creator policy, fail-closed reads (ADR 0019 §7, §8)."""

from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass

import pytest

from application.progress.lifecycle import OperationLifecycle
from application.progress.read import (
    CreatorOnlyReadPolicy,
    GetOperationProgress,
    OperationProgressView,
    ProgressMembershipRequiredError,
)
from application.progress.reporting import report_stage
from domain.progress import OperationReader, OperationSnapshot
from infrastructure.progress.memory_store import InMemoryOperationProgressStore
from test.application.progress.conftest import ALICE, OP_1, OP_2, WS
from test.log_record import flatten_log_record, operation_payload, operation_records

READER_ALICE = OperationReader(workspace_id=WS, principal_id="usr_alice")
READER_BOB = OperationReader(workspace_id=WS, principal_id="usr_bob")
READER_ALICE_OTHER_WS = OperationReader(workspace_id="ws_other", principal_id="usr_alice")

_VIEW_FIELDS = {
    "operation_id",
    "kind",
    "stage",
    "subject",
    "status",
    "sequence",
    "counts",
    "error_code",
    "started_at",
    "updated_at",
    "completed_at",
}


@dataclass(frozen=True)
class _Membership:
    status: str


class FakeMemberships:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], _Membership] = {
            ("usr_alice", WS): _Membership("active"),
            ("usr_bob", WS): _Membership("active"),
            ("usr_alice", "ws_other"): _Membership("active"),
        }

    def get_membership(self, principal_id: str, workspace_id: str) -> _Membership | None:
        return self.rows.get((principal_id, workspace_id))


@pytest.fixture
def memberships() -> FakeMemberships:
    return FakeMemberships()


@pytest.fixture
def reader(
    store: InMemoryOperationProgressStore, memberships: FakeMemberships
) -> GetOperationProgress:
    return GetOperationProgress(store, CreatorOnlyReadPolicy(), memberships)


def _start(lifecycle: OperationLifecycle, owner=ALICE, op: str = OP_1) -> None:
    with lifecycle.track(owner, kind="connector_sync", operation_id=op, subject="github"):
        report_stage("listing", processed=0)


def test_creator_with_membership_reads_safe_view(
    lifecycle: OperationLifecycle, reader: GetOperationProgress
) -> None:
    _start(lifecycle)
    view = reader.execute(READER_ALICE, OP_1)
    assert isinstance(view, OperationProgressView)
    assert view.operation_id == OP_1
    assert view.kind == "connector_sync"
    assert view.stage == "listing"
    assert view.subject == "github"
    assert view.status == "succeeded"
    assert {f.name for f in dataclasses.fields(view)} == _VIEW_FIELDS


def test_uppercase_id_reads_lowercase_record(
    lifecycle: OperationLifecycle, reader: GetOperationProgress
) -> None:
    _start(lifecycle)
    view = reader.execute(READER_ALICE, OP_1.upper())
    assert view is not None and view.operation_id == OP_1


def test_other_member_of_same_workspace_is_denied_as_not_found(
    lifecycle: OperationLifecycle, reader: GetOperationProgress
) -> None:
    _start(lifecycle)
    assert reader.execute(READER_BOB, OP_1) is None


def test_other_workspace_is_never_loaded(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    memberships: FakeMemberships,
) -> None:
    _start(lifecycle)
    seen: list[str] = []
    original = store.get

    def spy(workspace_id: str, operation_id: str) -> OperationSnapshot | None:
        seen.append(workspace_id)
        return original(workspace_id, operation_id)

    store.get = spy  # type: ignore[method-assign]
    use_case = GetOperationProgress(store, CreatorOnlyReadPolicy(), memberships)
    assert use_case.execute(READER_ALICE_OTHER_WS, OP_1) is None
    assert seen == ["ws_other"]


@pytest.mark.parametrize("status", [None, "revoked", "disabled", "invited"])
def test_creator_without_usable_membership_is_forbidden(
    lifecycle: OperationLifecycle,
    reader: GetOperationProgress,
    memberships: FakeMemberships,
    status: str | None,
) -> None:
    _start(lifecycle)
    if status is None:
        del memberships.rows[("usr_alice", WS)]
    else:
        memberships.rows[("usr_alice", WS)] = _Membership(status)
    with pytest.raises(ProgressMembershipRequiredError):
        reader.execute(READER_ALICE, OP_1)


def test_active_system_admin_without_membership_can_read_own_progress(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    memberships: FakeMemberships,
) -> None:
    """Active System Admin is membership-independent for progress reads (#509)."""
    del memberships.rows[("usr_alice", WS)]
    use_case = GetOperationProgress(
        store,
        CreatorOnlyReadPolicy(),
        memberships,
        membership_independent=lambda uid: uid == "usr_alice",
    )
    _start(lifecycle)
    view = use_case.execute(READER_ALICE, OP_1)
    assert view is not None
    assert view.operation_id == OP_1


def test_membership_independent_false_still_requires_membership(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    memberships: FakeMemberships,
) -> None:
    del memberships.rows[("usr_alice", WS)]
    use_case = GetOperationProgress(
        store,
        CreatorOnlyReadPolicy(),
        memberships,
        membership_independent=lambda _uid: False,
    )
    _start(lifecycle)
    with pytest.raises(ProgressMembershipRequiredError):
        use_case.execute(READER_ALICE, OP_1)


def test_revocation_mid_flight_fails_closed_while_work_continues(
    lifecycle: OperationLifecycle,
    reader: GetOperationProgress,
    memberships: FakeMemberships,
    store: InMemoryOperationProgressStore,
) -> None:
    with lifecycle.track(ALICE, kind="connector_sync", operation_id=OP_1):
        report_stage("listing")
        assert reader.execute(READER_ALICE, OP_1) is not None
        memberships.rows[("usr_alice", WS)] = _Membership("revoked")
        with pytest.raises(ProgressMembershipRequiredError):
            reader.execute(READER_ALICE, OP_1)
        report_stage("syncing_document", processed=1, total=2)
        business_result = "synced"
    assert business_result == "synced"
    snapshot = store.get(WS, OP_1)
    assert snapshot is not None and snapshot.stage == "syncing_document"


def test_invalid_id_returns_none_without_store_lookup(
    store: InMemoryOperationProgressStore, memberships: FakeMemberships
) -> None:
    calls: list[str] = []
    original = store.get

    def spy(workspace_id: str, operation_id: str) -> OperationSnapshot | None:
        calls.append(operation_id)
        return original(workspace_id, operation_id)

    store.get = spy  # type: ignore[method-assign]
    use_case = GetOperationProgress(store, CreatorOnlyReadPolicy(), memberships)
    for raw in ("nope", "", "x" * 5000, OP_1.replace("4111", "1111")):
        assert use_case.execute(READER_ALICE, raw) is None
    assert calls == []


def test_unknown_id_is_none(reader: GetOperationProgress) -> None:
    assert reader.execute(READER_ALICE, OP_2) is None


def test_workspace_wide_policy_still_returns_only_safe_fields(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    memberships: FakeMemberships,
) -> None:
    class AnyMemberPolicy:
        def can_read(self, reader: OperationReader, snapshot: OperationSnapshot) -> bool:
            return reader.workspace_id == snapshot.workspace_id

    _start(lifecycle)
    use_case = GetOperationProgress(store, AnyMemberPolicy(), memberships)
    view = use_case.execute(READER_BOB, OP_1)
    assert view is not None
    assert {f.name for f in dataclasses.fields(view)} == _VIEW_FIELDS
    rendered = repr(view)
    assert "usr_alice" not in rendered
    assert WS not in rendered


class _Exploding:
    def __init__(self, inner: object | None = None) -> None:
        self._inner = inner

    def get(self, *args: object) -> None:
        raise RuntimeError("store down")

    def can_read(self, *args: object) -> bool:
        raise RuntimeError("policy down")

    def get_membership(self, *args: object) -> None:
        raise RuntimeError("auth store down")


def test_store_error_is_not_found_and_logged_as_read_failed(
    memberships: FakeMemberships, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    use_case = GetOperationProgress(_Exploding(), CreatorOnlyReadPolicy(), memberships)  # type: ignore[arg-type]
    assert use_case.execute(READER_ALICE, OP_1) is None
    outcomes = [operation_payload(r)["outcome"] for r in operation_records(caplog.records, operation="operation_progress")]
    assert outcomes == ["progress_read_failed"]


def test_policy_error_is_not_found_and_logged_as_read_failed(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    memberships: FakeMemberships,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _start(lifecycle)
    caplog.set_level(logging.DEBUG)
    use_case = GetOperationProgress(store, _Exploding(), memberships)  # type: ignore[arg-type]
    assert use_case.execute(READER_ALICE, OP_1) is None
    outcomes = [operation_payload(r)["outcome"] for r in operation_records(caplog.records, operation="operation_progress")]
    assert outcomes == ["progress_read_failed"]


def test_membership_lookup_error_fails_closed_as_not_found(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _start(lifecycle)
    caplog.set_level(logging.DEBUG)
    use_case = GetOperationProgress(store, CreatorOnlyReadPolicy(), _Exploding())  # type: ignore[arg-type]
    assert use_case.execute(READER_ALICE, OP_1) is None
    outcomes = [operation_payload(r)["outcome"] for r in operation_records(caplog.records, operation="operation_progress")]
    assert outcomes == ["progress_read_failed"]


def test_membership_independent_error_fails_closed_as_not_found(
    lifecycle: OperationLifecycle,
    store: InMemoryOperationProgressStore,
    memberships: FakeMemberships,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Auth-store failures in membership_independent must not 500 (#707/#ADR0019)."""
    del memberships.rows[("usr_alice", WS)]
    _start(lifecycle)
    caplog.set_level(logging.DEBUG)

    def boom(_uid: str) -> bool:
        raise RuntimeError("could not read system role")

    use_case = GetOperationProgress(
        store, CreatorOnlyReadPolicy(), memberships, membership_independent=boom
    )
    assert use_case.execute(READER_ALICE, OP_1) is None
    outcomes = [
        operation_payload(r)["outcome"]
        for r in operation_records(caplog.records, operation="operation_progress")
    ]
    assert outcomes == ["progress_read_failed"]


def test_miss_and_deny_are_logged_as_miss_without_identifiers(
    lifecycle: OperationLifecycle,
    reader: GetOperationProgress,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _start(lifecycle)
    caplog.set_level(logging.DEBUG)
    assert reader.execute(READER_ALICE, OP_2) is None
    assert reader.execute(READER_BOB, OP_1) is None
    assert reader.execute(READER_ALICE, "garbage-id") is None
    records = operation_records(caplog.records, operation="operation_progress")
    assert [operation_payload(r)["outcome"] for r in records] == ["progress_read_miss"] * 3
    text = "\n".join(flatten_log_record(r) for r in caplog.records)
    for forbidden in (OP_1, OP_2, "garbage-id", "usr_alice", "usr_bob", "github"):
        assert forbidden not in text


def test_creator_policy_requires_matching_workspace_and_principal() -> None:
    from datetime import UTC, datetime

    from domain.progress import OperationStatus

    now = datetime.now(UTC)
    snapshot = OperationSnapshot(
        workspace_id=WS,
        operation_id=OP_1,
        principal_id="usr_alice",
        kind="chat_turn",
        stage=None,
        subject=None,
        status=OperationStatus.RUNNING,
        sequence=1,
        counts=None,
        error_code=None,
        started_at=now,
        updated_at=now,
        completed_at=None,
    )
    policy = CreatorOnlyReadPolicy()
    assert policy.can_read(READER_ALICE, snapshot)
    assert not policy.can_read(READER_BOB, snapshot)
    assert not policy.can_read(READER_ALICE_OTHER_WS, snapshot)
