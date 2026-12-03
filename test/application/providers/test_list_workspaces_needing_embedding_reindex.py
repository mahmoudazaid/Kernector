"""List workspaces needing embedding reindex after shared model change (#521/#380)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from application.chunking import CHUNKER_VERSION
from application.providers.list_workspaces_needing_embedding_reindex import (
    ListWorkspacesNeedingEmbeddingReindex,
)
from application.providers.reindex_guard import (
    ReindexRequired,
    require_ready_processing_fingerprint,
)
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ProcessingProfile,
    SourceReference,
    SourceType,
)
from infrastructure.catalog.sql_catalog import SqlDocumentCatalog
from infrastructure.catalog.workspace_fingerprint_inventory import (
    SqlWorkspaceFingerprintInventory,
)


def _profile(embedding_model: str = "embed-new") -> ProcessingProfile:
    return ProcessingProfile(
        chunker_version=CHUNKER_VERSION,
        chunk_size=800,
        chunk_overlap=100,
        embedding_model=embedding_model,
    )


def _doc(
    *,
    source_id: str,
    status: CatalogStatus = CatalogStatus.READY,
    processing_fingerprint: str | None,
) -> CatalogDocument:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return CatalogDocument(
        reference=SourceReference(
            source_type=SourceType.KNOWLEDGE_DOCUMENT, source_id=source_id
        ),
        file_name=f"{source_id}.md",
        title=source_id,
        content_format="markdown",
        status=status,
        created_at=now,
        updated_at=now,
        chunk_count=1,
        error=None,
        processing_fingerprint=processing_fingerprint,
    )


@dataclass
class FakeInventory:
    by_workspace: dict[str, list[CatalogDocument]] = field(default_factory=dict)

    def workspace_ids_needing_reindex(
        self, acceptable_fingerprints: tuple[str, ...] | set[str] | frozenset[str]
    ) -> tuple[str, ...]:
        acceptable = frozenset(acceptable_fingerprints)
        needed: list[str] = []
        for workspace_id, docs in sorted(self.by_workspace.items()):
            for doc in docs:
                if doc.status is not CatalogStatus.READY:
                    continue
                stored = doc.processing_fingerprint
                if stored is None or stored not in acceptable:
                    needed.append(workspace_id)
                    break
        return tuple(needed)


def test_processing_profile_inputs_are_process_global() -> None:
    """#380 FP inputs besides embedding identity come from process Settings today."""
    a = _profile("embed-a")
    b = ProcessingProfile(
        chunker_version=CHUNKER_VERSION,
        chunk_size=800,
        chunk_overlap=100,
        embedding_model="embed-a",
    )
    assert a.fingerprint == b.fingerprint
    changed_embed = _profile("embed-b")
    assert changed_embed.fingerprint != a.fingerprint


def test_lists_mismatch_and_null_ready_ignores_non_ready() -> None:
    current = _profile()
    inventory = FakeInventory(
        by_workspace={
            "ws-match": [_doc(source_id="1", processing_fingerprint=current.fingerprint)],
            "ws-null": [_doc(source_id="2", processing_fingerprint=None)],
            "ws-stale": [_doc(source_id="3", processing_fingerprint="old-fp")],
            "ws-failed-only": [
                _doc(
                    source_id="4",
                    status=CatalogStatus.FAILED,
                    processing_fingerprint="old-fp",
                )
            ],
        }
    )
    listed = ListWorkspacesNeedingEmbeddingReindex(inventory=inventory).execute(current)
    assert listed == ("ws-null", "ws-stale")


def test_empty_when_all_match() -> None:
    current = _profile()
    inventory = FakeInventory(
        by_workspace={
            "ws-a": [_doc(source_id="1", processing_fingerprint=current.fingerprint)],
        }
    )
    assert ListWorkspacesNeedingEmbeddingReindex(inventory=inventory).execute(current) == ()


def test_sql_adapter_lists_stale_workspaces_after_model_change(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    old = _profile("embed-old")
    new = _profile("embed-new")
    assert old.fingerprint != new.fingerprint

    SqlDocumentCatalog(path, "ws-ok").upsert(
        _doc(source_id="ok", processing_fingerprint=new.fingerprint)
    )
    SqlDocumentCatalog(path, "ws-stale").upsert(
        _doc(source_id="stale", processing_fingerprint=old.fingerprint)
    )
    SqlDocumentCatalog(path, "ws-null").upsert(
        _doc(source_id="null", processing_fingerprint=None)
    )
    SqlDocumentCatalog(path, "ws-failed").upsert(
        _doc(
            source_id="failed",
            status=CatalogStatus.FAILED,
            processing_fingerprint=old.fingerprint,
        )
    )

    listed = ListWorkspacesNeedingEmbeddingReindex(
        inventory=SqlWorkspaceFingerprintInventory(path)
    ).execute(new)
    assert listed == ("ws-null", "ws-stale")


def test_sql_inventory_aligns_with_per_workspace_guard(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    current = _profile("embed-new")
    SqlDocumentCatalog(path, "ws-stale").upsert(
        _doc(source_id="stale", processing_fingerprint="old")
    )
    listed = ListWorkspacesNeedingEmbeddingReindex(
        inventory=SqlWorkspaceFingerprintInventory(path)
    ).execute(current)
    assert "ws-stale" in listed

    catalog = SqlDocumentCatalog(path, "ws-stale")
    try:
        require_ready_processing_fingerprint(catalog, current)
        raised = False
    except ReindexRequired:
        raised = True
    assert raised
