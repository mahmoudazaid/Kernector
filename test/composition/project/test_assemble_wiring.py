"""Composition wiring for AssembleProjectContext (#673)."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.contracts import RetrieveRequest, RetrieveResponse
from composition.project.assemble import build_assemble_project_context
from composition.project.container import build_scope_resolvers
from infrastructure.config import load_settings
from infrastructure.connectors.google_drive.project_scope import (
    GoogleDriveSourceScopeResolver,
)


class _StubRetrieve:
    def execute(self, request: RetrieveRequest) -> RetrieveResponse:
        del request
        return RetrieveResponse(hits=())


def test_build_assemble_passes_drive_identity_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws-a")
    monkeypatch.setenv("CHROMA_PATH", str(tmp_path / "chroma"))
    captured: dict[str, object] = {}
    real = build_scope_resolvers

    def spy(*, drive_identity_store=None):
        captured["drive_identity_store"] = drive_identity_store
        return real(drive_identity_store=drive_identity_store)

    monkeypatch.setattr(
        "composition.project.assemble.build_scope_resolvers", spy
    )
    settings = load_settings()
    build_assemble_project_context(
        settings, workspace_id="ws-a", retrieve=_StubRetrieve()
    )

    store = captured.get("drive_identity_store")
    assert store is not None
    resolvers = real(drive_identity_store=store)
    drive = resolvers["google_drive"]
    assert isinstance(drive, GoogleDriveSourceScopeResolver)
    assert drive._identity_store is store  # noqa: SLF001
