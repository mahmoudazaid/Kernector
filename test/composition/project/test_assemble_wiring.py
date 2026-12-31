"""Composition wiring for AssembleProjectContext (#673 / #675)."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.contracts import RetrieveRequest, RetrieveResponse
from composition.project.assemble import build_assemble_project_context
from composition.project.container import build_scope_resolvers
from composition.project.sync_status import UnknownSyncStatusAdapter
from domain.project.context_outcomes import SyncOutcome
from domain.project.models import AssociationState, SourceAssociation, SourceScope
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


def test_build_assemble_wires_unknown_sync_status_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws-a")
    monkeypatch.setenv("CHROMA_PATH", str(tmp_path / "chroma"))
    settings = load_settings()
    use_case = build_assemble_project_context(
        settings, workspace_id="ws-a", retrieve=_StubRetrieve()
    )
    sync = use_case._sync_status  # noqa: SLF001
    assert isinstance(sync, UnknownSyncStatusAdapter)
    assoc = SourceAssociation(
        project_id="prj_proj",
        scope=SourceScope(
            connector_id="jira-1",
            scope_kind="project_key",
            scope_value="PROJ",
        ),
        roles=("business",),
        state=AssociationState.CONFIRMED,
        evidence=(),
        created_by="alice",
        version=1,
    )
    rows = sync.statuses_for("prj_proj", (assoc,))
    assert len(rows) == 1
    assert rows[0].last_sync_outcome is SyncOutcome.UNKNOWN
    assert rows[0].last_synced_at is None
    assert rows[0].revision is None


def test_build_assemble_wires_component_dependency_ports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws-a")
    monkeypatch.setenv("CHROMA_PATH", str(tmp_path / "chroma"))
    settings = load_settings()
    use_case = build_assemble_project_context(
        settings, workspace_id="ws-a", retrieve=_StubRetrieve()
    )
    assert use_case._list_project_relationships is not None  # noqa: SLF001
    assert use_case._components_for_project is not None  # noqa: SLF001
    assert use_case._component_ids_for is not None  # noqa: SLF001
