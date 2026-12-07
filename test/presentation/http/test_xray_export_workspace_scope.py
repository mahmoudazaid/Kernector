"""Seam 5: HTTP Xray export uses caller workspace; cross-workspace drafts fail (#569)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from composition.test_design.facade import TestDesignFacade
from domain.knowledge import SourceReference
from infrastructure.config import XraySettings
from packs.software_delivery.test_design.models import (
    GeneratedTestCase,
    TestCandidate,
    TestCoverageDraft,
)
from presentation.http.app import create_app
from presentation.http.deps import get_test_design_export_facade, get_trusted_caller
from test.composition.test_design.test_design_fakes import github_sources, settings_with_pack


DRAFT_ID = "draft-cross-ws"


class _Caller:
    def __init__(self, workspace_id: str) -> None:
        self.workspace_id = workspace_id
        self.user_id = "user-1"
        self.principal = type("P", (), {"user_id": "user-1"})()


def test_http_export_rejects_cross_workspace_draft(tmp_path: Path) -> None:
    settings = replace(
        settings_with_pack(workspace_id="ws_a"),
        xray=XraySettings(deployment="cloud", project_key="PROJ", link_type="Test"),
    )
    store = tmp_path / "workspace.sqlite"
    facade_a = TestDesignFacade(
        settings=settings,
        store_path=store,
        workspace_id="ws_a",
        sources=github_sources(),
    )
    reference = SourceReference("PROJ-1", "jira")
    draft = TestCoverageDraft(
        draft_id=DRAFT_ID,
        workspace_id="ws_a",
        conversation_id="c1",
        source_reference=reference,
        ticket_identifier="PROJ-1",
        source_provider="jira",
        status="case_editing",
        candidates=(
            TestCandidate(
                candidate_id="cand-1",
                title="t",
                category="positive",
                rationale="r",
                evidence_references=(reference,),
                selected=True,
                origin="suggested",
                test_type="manual",
            ),
        ),
        version=1,
        generated_cases=(
            GeneratedTestCase(
                candidate_id="cand-1",
                test_type="manual",
                automation_fit="applicable",
                automation_rationale="",
                availability="available",
                preconditions="",
                steps=("step",),
                expected_result="ok",
                gherkin="",
                user_edited=False,
            ),
        ),
    )
    version = facade_a._repository().create(draft).version

    app = create_app(cors_origins=())
    app.dependency_overrides[get_trusted_caller] = lambda: _Caller("ws_b")
    app.dependency_overrides[get_test_design_export_facade] = lambda: TestDesignFacade(
        settings=settings,
        store_path=store,
        workspace_id="ws_b",
        sources=github_sources(),
    )
    client = TestClient(app)
    response = client.post(
        f"/api/v1/test-design/drafts/{DRAFT_ID}/export/xray",
        json={"expected_version": version},
    )
    assert response.status_code in (404, 409)
