"""Test Design HTTP workspace scoping after process-bound gate removal (#568)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.test_design.facade import CreateTestDesignDraftFromContentRequest
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller
from infrastructure.config import DomainToolSettings, load_settings
from fastapi import HTTPException

from presentation.http import deps as http_deps
from presentation.http.app import create_app
from presentation.http.deps import (
    get_settings,
    get_test_design_drive_export_facade,
    get_test_design_export_facade,
    get_test_design_facade,
)
from test.composition.test_design.test_design_fakes import (
    FakeTestDesignChat,
    RecordingIssueReader,
    github_sources,
)


def _settings(tmp_path: Path, *, catalog_workspace: str = "ws_catalog"):
    settings = load_settings()
    return replace(
        settings,
        document_catalog=replace(
            settings.document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id=catalog_workspace,
        ),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
        jira_data_center=None,
    )


def _caller(workspace_id: str) -> ProjectAccessCaller:
    return ProjectAccessCaller(
        principal=Principal(user_id="usr_test", username="test"),
        workspace_id=workspace_id,
    )


def test_get_test_design_facade_accepts_non_catalog_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path, catalog_workspace="ws_catalog")
    monkeypatch.setattr(http_deps, "get_settings", lambda: settings)

    facade = get_test_design_facade(settings, _caller("ws_foreign"))

    assert facade._workspace_id == "ws_foreign"


def test_http_draft_reads_are_isolated_across_workspaces(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store_path = tmp_path / "workspace.sqlite"
    sources = github_sources(reader=RecordingIssueReader())

    def facade_for(workspace_id: str):
        from composition.test_design.facade import TestDesignFacade

        facade = TestDesignFacade(
            settings=settings,
            store_path=store_path,
            workspace_id=workspace_id,
            sources=sources,
        )
        facade._build_chat_model = lambda: FakeTestDesignChat()  # type: ignore[method-assign]
        return facade

    app_a = create_app(cors_origins=())
    app_a.dependency_overrides[get_settings] = lambda: settings
    app_a.dependency_overrides[get_test_design_facade] = lambda: facade_for("ws-a")
    client_a = TestClient(app_a)

    created = facade_for("ws-a").create_draft_from_content(
        CreateTestDesignDraftFromContentRequest(
            conversation_id="c1",
            ticket_identifier="LOGIN-1",
            title="Login",
            body="Acceptance criteria: users can log in.",
        )
    )

    got = client_a.get(f"/api/v1/test-design/drafts/{created.draft_id}")
    assert got.status_code == 200, got.text

    app_b = create_app(cors_origins=())
    app_b.dependency_overrides[get_settings] = lambda: settings
    app_b.dependency_overrides[get_test_design_facade] = lambda: facade_for("ws-b")
    client_b = TestClient(app_b)

    missing = client_b.get(f"/api/v1/test-design/drafts/{created.draft_id}")
    assert missing.status_code == 404, missing.text


def test_xray_export_is_workspace_scoped_while_drive_export_stays_process_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path, catalog_workspace="ws_catalog")
    monkeypatch.setattr(http_deps, "get_settings", lambda: settings)

    xray = get_test_design_export_facade(settings, _caller("ws_foreign"))
    assert xray._workspace_id == "ws_foreign"

    with pytest.raises(HTTPException) as denied:
        get_test_design_drive_export_facade(settings, _caller("ws_foreign"))

    assert denied.value.status_code == 403
    assert denied.value.detail == "Workspace is not available on this service."

    drive = get_test_design_drive_export_facade(settings, _caller("ws_catalog"))
    assert drive._workspace_id == "ws_catalog"
