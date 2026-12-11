"""Every tracked POST really enters the lifecycle, not just the OpenAPI header (ADR 0019 §4, §14 rule h)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any

import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient

from application.contracts import AskResponse, ConnectorSyncResponse
from application.decide_tool_approval import DecideToolApproval
from application.manage_documents import CreateResult
from application.progress.reporting import has_active_operation, mark_awaiting_input, report_stage
from domain.auth.principal import Principal
from domain.knowledge import CatalogDocument, CatalogStatus, SourceReference, SourceType
from domain.models import AgentTurnResult
from domain.project.access import ProjectAccessCaller
from domain.tool_approval import Decision, ToolApprovalDecisionLedger
from presentation.http.app import create_app
from presentation.http.deps import (
    DocumentOperations,
    get_ask_factory,
    get_document_operations,
    get_github_sync,
    get_google_drive_sync,
    get_jira_sync,
    get_progress_memberships,
    get_short_term_memory_runtime,
    get_trusted_caller,
    remember_trusted_caller,
)
from presentation.http.operation_tracking import OPERATION_ID_HEADER

CALLER = ProjectAccessCaller(
    principal=Principal(user_id="usr_route", username="route"), workspace_id="ws_route"
)
OP = "1b2c3d4e-5f6a-4b7c-8d9e-0f1a2b3c4d5e"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
Caller = Annotated[ProjectAccessCaller, Depends(get_trusted_caller)]


@dataclass(frozen=True)
class _Membership:
    status: str = "active"


class _Members:
    def get_membership(self, principal_id: str, workspace_id: str) -> _Membership:
        return _Membership()


def _trusted(request: Request) -> ProjectAccessCaller:
    remember_trusted_caller(request, CALLER)
    return CALLER


def _row(source_id: str = "src-1") -> CatalogDocument:
    return CatalogDocument(
        reference=SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT),
        file_name="guide.md",
        title="guide",
        content_format="markdown",
        status=CatalogStatus.READY,
        created_at=NOW,
        updated_at=NOW,
        chunk_count=1,
        error=None,
    )


def _sync_override(stage: str = "listing"):
    def dep(_caller: Caller):
        def run() -> ConnectorSyncResponse:
            assert has_active_operation()
            report_stage(stage, processed=0)
            return ConnectorSyncResponse(outcomes=())

        return run

    return dep


def _documents_override(_caller: Caller) -> DocumentOperations:
    def create(payload: Any, on_duplicate: Any) -> CreateResult:
        assert has_active_operation()
        report_stage("parsing")
        return CreateResult(document=_row())

    def update(reference: SourceReference, payload: Any) -> CatalogDocument:
        assert has_active_operation()
        report_stage("parsing")
        return _row(reference.source_id)

    unused = lambda *args, **kwargs: None  # noqa: E731
    return DocumentOperations(
        list=lambda: (),
        list_chunks=unused,  # type: ignore[arg-type]
        create=create,
        update_document_version=update,
        delete=unused,  # type: ignore[arg-type]
        get_content=unused,  # type: ignore[arg-type]
        supported_suffixes=frozenset({".md"}),
        max_upload_bytes=1024,
    )


class _PausingAsk:
    def execute(self, request: Any, settings: Any = None) -> AskResponse:
        assert has_active_operation()
        report_stage("routing")
        mark_awaiting_input()
        return AskResponse(answer="Review and approve.")


def _ask_override(_caller: Caller):
    return lambda runtime, source_locator=None: _PausingAsk()


@dataclass
class _Resumer:
    def resume_approval(
        self, *, conversation_id: str, approval_id: str, decision: Decision
    ) -> AgentTurnResult:
        assert has_active_operation()
        return AgentTurnResult(content="cancelled")


class _Runtime:
    def decide_tool_approval(self) -> DecideToolApproval:
        return DecideToolApproval(resumer=_Resumer(), ledger=ToolApprovalDecisionLedger())

    def take_approval_result(self, approval_id: str) -> None:
        return None


def _client(overrides: dict[Any, Any]) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_trusted_caller] = _trusted
    app.dependency_overrides[get_progress_memberships] = lambda: _Members()
    app.dependency_overrides.update(overrides)
    return TestClient(app)


def _poll(client: TestClient) -> dict[str, Any]:
    response = client.get(f"/api/v1/operations/{OP}")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("path", "dependency", "subject"),
    [
        ("/api/v1/connectors/github/sync", get_github_sync, "github"),
        ("/api/v1/connectors/google-drive/sync", get_google_drive_sync, "google_drive"),
        ("/api/v1/connectors/jira/sync", get_jira_sync, "jira"),
    ],
)
def test_connector_sync_routes_track_connector_sync(path: str, dependency: Any, subject: str) -> None:
    client = _client({dependency: _sync_override()})
    response = client.post(path, headers={OPERATION_ID_HEADER: OP})
    assert response.status_code == 200
    body = _poll(client)
    assert body["kind"] == "connector_sync"
    assert body["subject"] == subject
    assert body["stage"] == "listing"
    assert body["status"] == "succeeded"


def test_document_upload_tracks_document_ingest() -> None:
    client = _client({get_document_operations: _documents_override})
    response = client.post(
        "/api/v1/documents",
        headers={OPERATION_ID_HEADER: OP},
        files={"file": ("guide.md", b"# Guide\n", "text/markdown")},
    )
    assert response.status_code == 201
    body = _poll(client)
    assert body["kind"] == "document_ingest"
    assert body["subject"] is None
    assert body["stage"] == "parsing"
    assert body["status"] == "succeeded"


def test_document_version_tracks_document_ingest_with_source_subject() -> None:
    client = _client({get_document_operations: _documents_override})
    response = client.post(
        "/api/v1/documents/src-42/version",
        headers={OPERATION_ID_HEADER: OP},
        files={"file": ("guide.md", b"# Guide v2\n", "text/markdown")},
    )
    assert response.status_code == 200
    body = _poll(client)
    assert body["kind"] == "document_ingest"
    assert body["subject"] == "src-42"


def test_upload_validation_failure_marks_operation_failed() -> None:
    client = _client({get_document_operations: _documents_override})
    response = client.post(
        "/api/v1/documents",
        headers={OPERATION_ID_HEADER: OP},
        files={"file": ("guide.exe", b"MZ", "application/octet-stream")},
    )
    assert response.status_code == 422
    body = _poll(client)
    assert body["status"] == "failed"


def test_chat_ask_pause_is_awaiting_input() -> None:
    client = _client({get_ask_factory: _ask_override})
    response = client.post(
        "/api/v1/chat/ask",
        headers={OPERATION_ID_HEADER: OP},
        json={"query": "export please", "history": []},
    )
    assert response.status_code == 200
    body = _poll(client)
    assert body["kind"] == "chat_turn"
    assert body["status"] == "awaiting_input"
    assert body["stage"] == "awaiting_approval"


def test_approval_reject_is_cancelled_approval_rejected() -> None:
    client = _client({get_short_term_memory_runtime: lambda: _Runtime()})
    response = client.post(
        "/api/v1/chat/threads/conv-1/approvals/appr-1",
        headers={OPERATION_ID_HEADER: OP},
        json={"decision": "reject"},
    )
    assert response.status_code == 200
    assert response.json()["cancelled"] is True
    body = _poll(client)
    assert body["kind"] == "chat_turn"
    assert body["status"] == "cancelled"
    assert body["error_code"] == "approval_rejected"
