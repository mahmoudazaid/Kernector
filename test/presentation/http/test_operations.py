"""HTTP 1A progress: header on POST, poll GET, bounded 404, authz, no-store (ADR 0019 §5, §7, §11)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Annotated

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient

from application.contracts import (
    ConnectorSyncOutcome,
    ConnectorSyncResponse,
    ConnectorSyncStatus,
)
from application.errors import GitHubNotConnectedError
from application.progress.reporting import report_stage
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller
from presentation.http.app import create_app
from presentation.http.deps import (
    get_github_sync,
    get_progress_memberships,
    get_progress_runtime,
    get_settings,
    get_trusted_caller,
    remember_trusted_caller,
)
from presentation.http.operation_tracking import OPERATION_ID_HEADER

WS = "ws_progress"
ALICE = ProjectAccessCaller(
    principal=Principal(user_id="usr_alice", username="alice"), workspace_id=WS
)
BOB = ProjectAccessCaller(
    principal=Principal(user_id="usr_bob", username="bob"), workspace_id=WS
)
ALICE_OTHER_WS = ProjectAccessCaller(
    principal=Principal(user_id="usr_alice", username="alice"), workspace_id="ws_other"
)
OP_1 = "6c0d4a8e-2f1b-4c3d-9e5f-7a8b9c0d1e2f"
OP_2 = "7d1e5b9f-3a2c-4d4e-8f6a-8b9c0d1e2f3a"

_SYNC_BODY = ConnectorSyncResponse(
    outcomes=(ConnectorSyncOutcome("a", ConnectorSyncStatus.INGESTED, 2, 2, 0),)
)


@dataclass(frozen=True)
class _Membership:
    status: str = "active"


class _Members:
    def __init__(self) -> None:
        self.revoked: set[tuple[str, str]] = set()

    def get_membership(self, principal_id: str, workspace_id: str) -> _Membership | None:
        if (principal_id, workspace_id) in self.revoked:
            return _Membership("revoked")
        return _Membership()


class Harness:
    """Test app with a switchable trusted caller and controllable sync."""

    def __init__(self) -> None:
        self.app = create_app()
        self.caller: ProjectAccessCaller | None = ALICE
        self.members = _Members()
        self.sync_calls = 0
        self.sync_impl = lambda: _SYNC_BODY

        def trusted(request: Request) -> ProjectAccessCaller:
            from fastapi import HTTPException

            if self.caller is None:
                raise HTTPException(status_code=401, detail="Authentication is required.")
            remember_trusted_caller(request, self.caller)
            return self.caller

        def sync_dep(
            _caller: Annotated[ProjectAccessCaller, Depends(get_trusted_caller)],
        ):
            def run() -> ConnectorSyncResponse:
                self.sync_calls += 1
                return self.sync_impl()

            return run

        self.app.dependency_overrides[get_trusted_caller] = trusted
        self.app.dependency_overrides[get_github_sync] = sync_dep
        self.app.dependency_overrides[get_progress_memberships] = lambda: self.members
        self.client = TestClient(self.app)

    def sync(self, *headers: tuple[str, str]):
        return self.client.post("/api/v1/connectors/github/sync", headers=list(headers))

    def poll(self, operation_id: str):
        return self.client.get(f"/api/v1/operations/{operation_id}")


@pytest.fixture
def harness() -> Harness:
    return Harness()


def _header(value: str) -> tuple[str, str]:
    return (OPERATION_ID_HEADER, value)


def test_tracked_sync_is_pollable_with_safe_view(harness: Harness) -> None:
    response = harness.sync(_header(OP_1))
    assert response.status_code == 200
    polled = harness.poll(OP_1)
    assert polled.status_code == 200
    assert polled.headers["cache-control"] == "no-store"
    body = polled.json()
    assert body["operation_id"] == OP_1
    assert body["kind"] == "connector_sync"
    assert body["subject"] == "github"
    assert body["status"] == "succeeded"
    assert body["sequence"] >= 2
    assert body["completed_at"] is not None
    assert set(body) == {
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
    for forbidden in ("update_token", "workspace_id", "principal_id", "usr_alice", WS):
        assert forbidden not in polled.text


def test_post_body_is_identical_with_and_without_header(harness: Harness) -> None:
    plain = harness.sync()
    tracked = harness.sync(_header(OP_1))
    invalid = harness.sync(_header("not-a-uuid"))
    assert plain.status_code == tracked.status_code == invalid.status_code == 200
    assert plain.json() == tracked.json() == invalid.json()
    assert harness.sync_calls == 3


def test_uppercase_header_is_pollable_lowercase(harness: Harness) -> None:
    harness.sync(_header(OP_1.upper()))
    assert harness.poll(OP_1).status_code == 200


def test_missing_and_invalid_headers_are_untracked(harness: Harness) -> None:
    harness.sync()
    harness.sync(_header("definitely-not-a-uuid"))
    assert harness.poll(OP_1).status_code == 404


def test_repeated_header_is_untracked_even_when_values_are_valid(harness: Harness) -> None:
    response = harness.sync(_header(OP_1), _header(OP_1))
    assert response.status_code == 200
    assert harness.poll(OP_1).status_code == 404


def test_duplicate_id_runs_business_again_without_touching_record(harness: Harness) -> None:
    harness.sync(_header(OP_1))
    first = harness.poll(OP_1).json()
    harness.sync_impl = lambda: (_ for _ in ()).throw(GitHubNotConnectedError("x"))
    second = harness.sync(_header(OP_1))
    assert second.status_code == 409
    assert harness.sync_calls == 2
    assert harness.poll(OP_1).json() == first


def test_failed_post_keeps_error_body_and_progress_fails(harness: Harness) -> None:
    harness.sync_impl = lambda: (_ for _ in ()).throw(GitHubNotConnectedError("x"))
    baseline = harness.sync()
    tracked = harness.sync(_header(OP_1))
    assert tracked.status_code == baseline.status_code == 409
    assert tracked.json() == baseline.json()
    body = harness.poll(OP_1).json()
    assert body["status"] == "failed"
    assert body["error_code"] == "not_configured"


def test_unknown_and_invalid_ids_return_identical_404(harness: Harness) -> None:
    unknown = harness.poll(OP_2)
    assert unknown.status_code == 404
    assert unknown.headers["cache-control"] == "no-store"
    invalid = harness.poll("not-an-id")
    assert invalid.status_code == 404
    assert invalid.headers["cache-control"] == "no-store"
    strip = lambda body: {k: v for k, v in body.items() if k != "instance"}  # noqa: E731
    assert strip(unknown.json()) == strip(invalid.json())


def test_deny_and_miss_bodies_are_identical_for_same_id(harness: Harness) -> None:
    harness.caller = BOB
    miss = harness.poll(OP_1)
    harness.caller = ALICE
    harness.sync(_header(OP_1))
    harness.caller = BOB
    deny = harness.poll(OP_1)
    harness.caller = ALICE_OTHER_WS
    other_ws = harness.poll(OP_1)
    assert miss.status_code == deny.status_code == other_ws.status_code == 404
    assert miss.json() == deny.json() == other_ws.json()
    assert miss.headers["cache-control"] == deny.headers["cache-control"] == "no-store"


def test_unauthenticated_poll_is_401(harness: Harness) -> None:
    harness.sync(_header(OP_1))
    harness.caller = None
    assert harness.poll(OP_1).status_code == 401


def test_real_dependency_without_session_is_401() -> None:
    client = TestClient(create_app())
    assert client.get(f"/api/v1/operations/{OP_1}").status_code == 401


def test_revoked_membership_is_403_even_for_creator(harness: Harness) -> None:
    harness.sync(_header(OP_1))
    harness.members.revoked.add(("usr_alice", WS))
    response = harness.poll(OP_1)
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"


def test_store_failure_on_read_is_identical_404(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    harness.sync(_header(OP_1))
    miss = harness.poll(OP_2).json()
    store = get_progress_runtime().store

    def broken(*args: object) -> None:
        raise RuntimeError("store down")

    monkeypatch.setattr(store, "get", broken)
    failed = harness.poll(OP_1)
    assert failed.status_code == 404
    strip = lambda body: {k: v for k, v in body.items() if k != "instance"}  # noqa: E731
    assert strip(failed.json()) == strip(miss)


def test_capacity_evicts_finished_and_never_blocks_post(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPERATION_PROGRESS_MAX_RECORDS", "1")
    get_settings.cache_clear()
    get_progress_runtime.cache_clear()
    assert get_progress_runtime().store is not None
    assert harness.sync(_header(OP_1)).status_code == 200
    assert harness.sync(_header(OP_2)).status_code == 200
    assert harness.poll(OP_1).status_code == 404
    assert harness.poll(OP_2).status_code == 200


def test_poll_stays_responsive_during_blocking_post(harness: Harness) -> None:
    entered = threading.Event()
    release = threading.Event()

    def slow_sync() -> ConnectorSyncResponse:
        report_stage("listing", processed=0)
        report_stage("syncing_document", processed=1, total=4)
        entered.set()
        assert release.wait(10)
        return _SYNC_BODY

    harness.sync_impl = slow_sync
    results: dict[str, int] = {}

    def post() -> None:
        results["status"] = harness.sync(_header(OP_1)).status_code

    worker = threading.Thread(target=post)
    worker.start()
    try:
        assert entered.wait(10)
        started = time.monotonic()
        running = harness.poll(OP_1)
        elapsed = time.monotonic() - started
        assert running.status_code == 200
        body = running.json()
        assert body["status"] == "running"
        assert body["stage"] == "syncing_document"
        assert body["counts"] == {"processed": 1, "total": 4}
        assert body["completed_at"] is None
        assert elapsed < 5
    finally:
        release.set()
        worker.join(10)
    assert results["status"] == 200
    assert harness.poll(OP_1).json()["status"] == "succeeded"


def test_early_poll_before_post_creates_nothing(harness: Harness) -> None:
    assert harness.poll(OP_1).status_code == 404
    harness.sync(_header(OP_1))
    assert harness.poll(OP_1).status_code == 200


def test_openapi_documents_get_route_without_internal_fields() -> None:
    schema = create_app().openapi()
    operation = schema["paths"]["/api/v1/operations/{operation_id}"]["get"]
    assert "200" in operation["responses"]
    for code in ("401", "403", "404"):
        assert code in operation["responses"]
    view = schema["components"]["schemas"]["OperationProgressResponse"]
    properties = set(view["properties"])
    assert "update_token" not in properties
    assert "workspace_id" not in properties
    assert "principal_id" not in properties
    assert "update_token" not in str(schema)


_TRACKED_POSTS = (
    "/api/v1/connectors/github/sync",
    "/api/v1/connectors/google-drive/sync",
    "/api/v1/connectors/jira/sync",
    "/api/v1/documents",
    "/api/v1/documents/{source_id}/version",
    "/api/v1/chat/ask",
    "/api/v1/chat/threads/{conversation_id}/approvals/{approval_id}",
)


@pytest.mark.parametrize("path", _TRACKED_POSTS)
def test_tracked_posts_declare_operation_id_header(path: str) -> None:
    schema = create_app().openapi()
    paths = schema["paths"]
    matched = paths.get(path) or next(
        (value for key, value in paths.items() if key.replace(":path", "") == path),
        None,
    )
    assert matched is not None, path
    parameters = matched["post"].get("parameters", [])
    headers = [p for p in parameters if p.get("in") == "header"]
    assert any(p["name"] == OPERATION_ID_HEADER for p in headers), path
    header = next(p for p in headers if p["name"] == OPERATION_ID_HEADER)
    assert header.get("required") is not True
