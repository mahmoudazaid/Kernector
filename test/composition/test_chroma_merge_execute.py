"""Chroma catalog↔workspace merge executor (#574 S2/S3)."""

from __future__ import annotations

from datetime import UTC, datetime

from composition.sqlite_migrate.chroma_workspace import (
    MERGE_ACTION_ALREADY_HEALTHY,
    MERGE_ACTION_COPY_MISSING,
    MERGE_ACTION_DEGRADE_COLLISION,
    MERGE_ACTION_DEGRADE_MISSING_LEGACY,
    MERGE_ACTION_DEGRADE_UNPROVEN,
    StoredVectorRecord,
    execute_chroma_workspace_merge,
)
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    DocumentChunk,
    EmbeddedChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from test.document_doubles import InMemoryDocumentCatalog

PROFILE = "profile-current"


def _now() -> datetime:
    return datetime(2024, 1, 1, tzinfo=UTC)


def _catalog_row(
    source_id: str,
    *,
    status: CatalogStatus = CatalogStatus.READY,
    chunk_count: int = 1,
) -> CatalogDocument:
    return CatalogDocument(
        reference=SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT),
        file_name=f"{source_id}.md",
        title=source_id,
        content_format="text/markdown",
        status=status,
        created_at=_now(),
        updated_at=_now(),
        chunk_count=chunk_count,
        error=None,
    )


def _record(
    *,
    record_id: str,
    source_id: str,
    chunk_index: int = 0,
    chunk_sha256: str | None = "sha-a",
    embedding_profile: str | None = PROFILE,
) -> StoredVectorRecord:
    return StoredVectorRecord(
        record_id=record_id,
        source_type=str(SourceType.KNOWLEDGE_DOCUMENT),
        source_id=source_id,
        chunk_index=chunk_index,
        chunk_sha256=chunk_sha256,
        embedding_profile=embedding_profile,
    )


def _embedded(
    *,
    record_id: str,
    source_id: str,
    chunk_index: int = 0,
    content: str = "body",
) -> EmbeddedChunk:
    return EmbeddedChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(
                SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT)
            ),
            index=chunk_index,
            content=content,
        ),
        vector=[1.0, 0.0, 0.0],
        embedding_profile=PROFILE,
    )


class _FakeStores:
    def __init__(
        self,
        *,
        legacy: dict[str, EmbeddedChunk],
        workspace: dict[str, EmbeddedChunk] | None = None,
    ) -> None:
        self.legacy = dict(legacy)
        self.workspace = dict(workspace or {})
        self.upsert_batches: list[tuple[str, ...]] = []
        self.fail_upsert_ids: set[str] = set()

    def load_legacy(self, record_ids: list[str]) -> list[EmbeddedChunk]:
        return [self.legacy[record_id] for record_id in record_ids]

    def upsert_workspace(self, embedded: list[EmbeddedChunk]) -> None:
        ids = tuple(
            f"{item.chunk.metadata.reference.source_type}:"
            f"{item.chunk.metadata.reference.source_id}#{item.chunk.index}"
            for item in embedded
        )
        self.upsert_batches.append(ids)
        for record_id in ids:
            if record_id in self.fail_upsert_ids:
                raise RuntimeError(f"upsert failed for {record_id}")
        for item, record_id in zip(embedded, ids, strict=True):
            self.workspace[record_id] = item


def test_execute_copies_whole_source_then_leaves_ready() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-a", chunk_count=2))
    legacy_records = (
        _record(record_id="knowledge_document:doc-a#0", source_id="doc-a", chunk_index=0),
        _record(record_id="knowledge_document:doc-a#1", source_id="doc-a", chunk_index=1),
    )
    stores = _FakeStores(
        legacy={
            "knowledge_document:doc-a#0": _embedded(
                record_id="knowledge_document:doc-a#0",
                source_id="doc-a",
                chunk_index=0,
            ),
            "knowledge_document:doc-a#1": _embedded(
                record_id="knowledge_document:doc-a#1",
                source_id="doc-a",
                chunk_index=1,
            ),
        }
    )

    result = execute_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy_records,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
        load_legacy_embedded=stores.load_legacy,
        upsert_workspace=stores.upsert_workspace,
        clock=_now,
    )

    assert len(stores.upsert_batches) == 1
    assert set(stores.upsert_batches[0]) == {
        "knowledge_document:doc-a#0",
        "knowledge_document:doc-a#1",
    }
    doc = catalog.get(SourceReference("doc-a", SourceType.KNOWLEDGE_DOCUMENT))
    assert doc is not None
    assert doc.status is CatalogStatus.READY
    assert result.sources[0].action == MERGE_ACTION_COPY_MISSING


def test_execute_collision_writes_nothing_marks_degraded_continues() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-collide", chunk_count=2))
    catalog.upsert(_catalog_row("doc-copy", chunk_count=1))
    workspace = (
        _record(
            record_id="knowledge_document:doc-collide#0",
            source_id="doc-collide",
            chunk_index=0,
            chunk_sha256="sha-workspace",
        ),
    )
    legacy = (
        _record(
            record_id="knowledge_document:doc-collide#0",
            source_id="doc-collide",
            chunk_index=0,
            chunk_sha256="sha-legacy",
        ),
        _record(
            record_id="knowledge_document:doc-collide#1",
            source_id="doc-collide",
            chunk_index=1,
        ),
        _record(
            record_id="knowledge_document:doc-copy#0",
            source_id="doc-copy",
        ),
    )
    stores = _FakeStores(
        legacy={
            "knowledge_document:doc-collide#0": _embedded(
                record_id="knowledge_document:doc-collide#0",
                source_id="doc-collide",
            ),
            "knowledge_document:doc-collide#1": _embedded(
                record_id="knowledge_document:doc-collide#1",
                source_id="doc-collide",
                chunk_index=1,
            ),
            "knowledge_document:doc-copy#0": _embedded(
                record_id="knowledge_document:doc-copy#0",
                source_id="doc-copy",
            ),
        },
        workspace={
            "knowledge_document:doc-collide#0": _embedded(
                record_id="knowledge_document:doc-collide#0",
                source_id="doc-collide",
                content="workspace",
            ),
        },
    )

    result = execute_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=workspace,
        current_embedding_profile=PROFILE,
        load_legacy_embedded=stores.load_legacy,
        upsert_workspace=stores.upsert_workspace,
        clock=_now,
    )

    by_id = {row.source_id: row for row in result.sources}
    assert by_id["doc-collide"].action == MERGE_ACTION_DEGRADE_COLLISION
    assert by_id["doc-copy"].action == MERGE_ACTION_COPY_MISSING
    collide = catalog.get(SourceReference("doc-collide", SourceType.KNOWLEDGE_DOCUMENT))
    assert collide is not None
    assert collide.status is CatalogStatus.DEGRADED
    assert collide.error
    assert "knowledge_document:doc-collide#0" not in {
        rid for batch in stores.upsert_batches for rid in batch
    }
    assert stores.workspace["knowledge_document:doc-collide#0"].chunk.content == (
        "workspace"
    )
    assert "knowledge_document:doc-copy#0" in stores.workspace


def test_execute_unproven_mixed_profile_marks_degraded_without_copy() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-old", chunk_count=2))
    legacy = (
        _record(
            record_id="knowledge_document:doc-old#0",
            source_id="doc-old",
            chunk_index=0,
            embedding_profile=None,
        ),
        _record(
            record_id="knowledge_document:doc-old#1",
            source_id="doc-old",
            chunk_index=1,
            embedding_profile=PROFILE,
        ),
    )
    stores = _FakeStores(legacy={})

    result = execute_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
        load_legacy_embedded=stores.load_legacy,
        upsert_workspace=stores.upsert_workspace,
        clock=_now,
    )

    assert result.sources[0].action == MERGE_ACTION_DEGRADE_UNPROVEN
    assert stores.upsert_batches == []
    doc = catalog.get(SourceReference("doc-old", SourceType.KNOWLEDGE_DOCUMENT))
    assert doc is not None
    assert doc.status is CatalogStatus.DEGRADED


def test_execute_true_legacy_without_profile_copies() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-legacy", chunk_count=1))
    record_id = "knowledge_document:doc-legacy#0"
    legacy = (
        _record(
            record_id=record_id,
            source_id="doc-legacy",
            embedding_profile=None,
            chunk_sha256=None,
        ),
    )
    stores = _FakeStores(
        legacy={
            record_id: _embedded(
                record_id=record_id,
                source_id="doc-legacy",
                content="legacy-body",
            )
        }
    )

    result = execute_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
        load_legacy_embedded=stores.load_legacy,
        upsert_workspace=stores.upsert_workspace,
        clock=_now,
    )

    assert result.sources[0].action == MERGE_ACTION_COPY_MISSING
    assert record_id in stores.workspace
    doc = catalog.get(SourceReference("doc-legacy", SourceType.KNOWLEDGE_DOCUMENT))
    assert doc is not None
    assert doc.status is CatalogStatus.READY


def test_execute_already_healthy_is_noop() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-ok", chunk_count=1))
    workspace = (_record(record_id="knowledge_document:doc-ok#0", source_id="doc-ok"),)
    stores = _FakeStores(
        legacy={},
        workspace={
            "knowledge_document:doc-ok#0": _embedded(
                record_id="knowledge_document:doc-ok#0",
                source_id="doc-ok",
            )
        },
    )

    result = execute_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=(),
        workspace_chunks=workspace,
        current_embedding_profile=PROFILE,
        load_legacy_embedded=stores.load_legacy,
        upsert_workspace=stores.upsert_workspace,
        clock=_now,
    )

    assert result.sources[0].action == MERGE_ACTION_ALREADY_HEALTHY
    assert stores.upsert_batches == []
    doc = catalog.get(SourceReference("doc-ok", SourceType.KNOWLEDGE_DOCUMENT))
    assert doc is not None
    assert doc.status is CatalogStatus.READY


def test_execute_completion_requires_expected_ids_in_workspace() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-a", chunk_count=1))
    legacy_records = (
        _record(record_id="knowledge_document:doc-a#0", source_id="doc-a"),
    )
    stores = _FakeStores(
        legacy={
            "knowledge_document:doc-a#0": _embedded(
                record_id="knowledge_document:doc-a#0",
                source_id="doc-a",
            )
        }
    )
    # Simulate upsert that claims success but does not persist.
    def upsert_without_persist(embedded: list[EmbeddedChunk]) -> None:
        stores.upsert_batches.append(
            tuple(
                f"{item.chunk.metadata.reference.source_type}:"
                f"{item.chunk.metadata.reference.source_id}#{item.chunk.index}"
                for item in embedded
            )
        )

    from composition.sqlite_migrate.chroma_workspace import ChromaMigrateError
    import pytest

    with pytest.raises(ChromaMigrateError, match="completion verify failed"):
        execute_chroma_workspace_merge(
            owner_workspace_id="local",
            catalog=catalog,
            legacy_chunks=legacy_records,
            workspace_chunks=(),
            current_embedding_profile=PROFILE,
            load_legacy_embedded=stores.load_legacy,
            upsert_workspace=upsert_without_persist,
            clock=_now,
            workspace_record_ids=lambda: set(stores.workspace),
        )


def test_layout_marker_blocked_when_catalog_empty_and_legacy_remains() -> None:
    from composition.sqlite_migrate.chroma_workspace import (
        ChromaMergeDiagnostic,
        should_write_layout_marker,
    )

    diagnostic = ChromaMergeDiagnostic(owner_workspace_id="local", sources=())
    assert (
        should_write_layout_marker(
            diagnostic,
            legacy_vector_count=3,
            workspace_vector_count=0,
        )
        is False
    )


def test_layout_marker_allowed_when_all_sources_classified() -> None:
    from composition.sqlite_migrate.chroma_workspace import (
        ChromaMergeDiagnostic,
        SourceMergeReport,
        should_write_layout_marker,
    )

    diagnostic = ChromaMergeDiagnostic(
        owner_workspace_id="local",
        sources=(
            SourceMergeReport(
                source_id="doc-a",
                source_type="knowledge_document",
                catalog_status="ready",
                catalog_chunk_count=1,
                workspace_vector_count=1,
                workspace_chunk_ids=("id-a",),
                legacy_vector_count=1,
                legacy_chunk_ids=("id-a",),
                action=MERGE_ACTION_ALREADY_HEALTHY,
                reason="ok",
            ),
            SourceMergeReport(
                source_id="doc-b",
                source_type="knowledge_document",
                catalog_status="degraded",
                catalog_chunk_count=1,
                workspace_vector_count=0,
                workspace_chunk_ids=(),
                legacy_vector_count=0,
                legacy_chunk_ids=(),
                action=MERGE_ACTION_DEGRADE_MISSING_LEGACY,
                reason="missing",
            ),
        ),
    )
    assert (
        should_write_layout_marker(
            diagnostic,
            legacy_vector_count=1,
            workspace_vector_count=1,
        )
        is True
    )


def test_rerun_resumes_missing_copy_without_wiping_workspace() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-a", chunk_count=2))
    legacy_records = (
        _record(
            record_id="knowledge_document:doc-a#0",
            source_id="doc-a",
            chunk_index=0,
        ),
        _record(
            record_id="knowledge_document:doc-a#1",
            source_id="doc-a",
            chunk_index=1,
        ),
    )
    stores = _FakeStores(
        legacy={
            "knowledge_document:doc-a#0": _embedded(
                record_id="knowledge_document:doc-a#0",
                source_id="doc-a",
                chunk_index=0,
            ),
            "knowledge_document:doc-a#1": _embedded(
                record_id="knowledge_document:doc-a#1",
                source_id="doc-a",
                chunk_index=1,
            ),
        },
        workspace={
            "knowledge_document:doc-a#0": _embedded(
                record_id="knowledge_document:doc-a#0",
                source_id="doc-a",
                chunk_index=0,
            ),
        },
    )
    workspace_chunks = (
        _record(
            record_id="knowledge_document:doc-a#0",
            source_id="doc-a",
            chunk_index=0,
        ),
    )

    result = execute_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy_records,
        workspace_chunks=workspace_chunks,
        current_embedding_profile=PROFILE,
        load_legacy_embedded=stores.load_legacy,
        upsert_workspace=stores.upsert_workspace,
        clock=_now,
    )

    assert result.sources[0].action == MERGE_ACTION_COPY_MISSING
    assert stores.upsert_batches == [("knowledge_document:doc-a#1",)]
    assert "knowledge_document:doc-a#0" in stores.workspace
    assert "knowledge_document:doc-a#1" in stores.workspace


def test_execute_partial_legacy_degrades_without_partial_copy() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-partial", chunk_count=2))
    legacy = (
        _record(
            record_id="knowledge_document:doc-partial#0",
            source_id="doc-partial",
            chunk_index=0,
        ),
    )
    stores = _FakeStores(
        legacy={
            "knowledge_document:doc-partial#0": _embedded(
                record_id="knowledge_document:doc-partial#0",
                source_id="doc-partial",
            )
        }
    )

    result = execute_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
        load_legacy_embedded=stores.load_legacy,
        upsert_workspace=stores.upsert_workspace,
        clock=_now,
    )

    assert result.sources[0].action == MERGE_ACTION_DEGRADE_MISSING_LEGACY
    assert stores.upsert_batches == []
    doc = catalog.get(SourceReference("doc-partial", SourceType.KNOWLEDGE_DOCUMENT))
    assert doc is not None
    assert doc.status is CatalogStatus.DEGRADED
