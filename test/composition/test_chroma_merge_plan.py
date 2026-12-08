"""Chroma catalog↔workspace merge planner (#574)."""

from __future__ import annotations

from datetime import UTC, datetime

from composition.sqlite_migrate.chroma_workspace import (
    MERGE_ACTION_ALREADY_DEGRADED,
    MERGE_ACTION_ALREADY_HEALTHY,
    MERGE_ACTION_COPY_MISSING,
    MERGE_ACTION_DEGRADE_COLLISION,
    MERGE_ACTION_DEGRADE_INCOMPATIBLE_PROFILE,
    MERGE_ACTION_DEGRADE_MISSING_LEGACY,
    MERGE_ACTION_DEGRADE_UNPROVEN,
    StoredVectorRecord,
    plan_chroma_workspace_merge,
)
from domain.knowledge import CatalogDocument, CatalogStatus, SourceReference, SourceType
from test.document_doubles import InMemoryDocumentCatalog

PROFILE = "profile-current"
OTHER_PROFILE = "profile-other"


def _now() -> datetime:
    return datetime(2024, 1, 1, tzinfo=UTC)


def _catalog_row(
    source_id: str,
    *,
    status: CatalogStatus = CatalogStatus.READY,
    chunk_count: int = 1,
    processing_fingerprint: str | None = None,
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
        processing_fingerprint=processing_fingerprint,
    )


def _record(
    *,
    record_id: str,
    source_id: str,
    chunk_index: int = 0,
    chunk_sha256: str | None = "sha-a",
    embedding_profile: str | None = PROFILE,
    source_type: str = str(SourceType.KNOWLEDGE_DOCUMENT),
) -> StoredVectorRecord:
    return StoredVectorRecord(
        record_id=record_id,
        source_type=source_type,
        source_id=source_id,
        chunk_index=chunk_index,
        chunk_sha256=chunk_sha256,
        embedding_profile=embedding_profile,
    )


def test_dry_run_plans_copy_missing_without_mutating_inputs() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-missing", chunk_count=1))
    legacy = (_record(record_id="id-1", source_id="doc-missing"),)
    workspace: tuple[StoredVectorRecord, ...] = ()

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=workspace,
        current_embedding_profile=PROFILE,
    )

    assert diagnostic.owner_workspace_id == "local"
    assert len(diagnostic.sources) == 1
    report = diagnostic.sources[0]
    assert report.source_id == "doc-missing"
    assert report.catalog_status == CatalogStatus.READY.value
    assert report.catalog_chunk_count == 1
    assert report.workspace_vector_count == 0
    assert report.workspace_chunk_ids == ()
    assert report.legacy_vector_count == 1
    assert report.legacy_chunk_ids == ("id-1",)
    assert report.action == MERGE_ACTION_COPY_MISSING
    assert catalog.get(
        SourceReference("doc-missing", SourceType.KNOWLEDGE_DOCUMENT)
    ).status is CatalogStatus.READY
    assert catalog.get(
        SourceReference("doc-missing", SourceType.KNOWLEDGE_DOCUMENT)
    ).chunk_count == 1


def test_dry_run_already_healthy_when_workspace_matches_catalog() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-ok", chunk_count=1))
    workspace = (_record(record_id="id-1", source_id="doc-ok"),)

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=(),
        workspace_chunks=workspace,
        current_embedding_profile=PROFILE,
    )

    report = diagnostic.sources[0]
    assert report.action == MERGE_ACTION_ALREADY_HEALTHY
    assert report.workspace_vector_count == 1


def test_dry_run_degrades_missing_legacy() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-gone", chunk_count=2))

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=(),
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_DEGRADE_MISSING_LEGACY


def test_dry_run_copies_true_legacy_without_embedding_profile() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-legacy", chunk_count=1))
    legacy = (
        _record(
            record_id="id-1",
            source_id="doc-legacy",
            embedding_profile=None,
            chunk_sha256=None,
        ),
    )

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_COPY_MISSING


def test_dry_run_degrades_true_legacy_when_processing_fingerprint_mismatches() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(
        _catalog_row(
            "doc-old",
            chunk_count=1,
            processing_fingerprint="fp-old-model",
        )
    )
    legacy = (
        _record(
            record_id="id-1",
            source_id="doc-old",
            embedding_profile=None,
            chunk_sha256=None,
        ),
    )

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
        acceptable_processing_fingerprints=frozenset({"fp-current"}),
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_DEGRADE_INCOMPATIBLE_PROFILE


def test_dry_run_degrades_true_legacy_when_processing_fingerprint_is_null() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-null-fp", chunk_count=1))
    legacy = (
        _record(
            record_id="id-1",
            source_id="doc-null-fp",
            embedding_profile=None,
            chunk_sha256=None,
        ),
    )

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
        acceptable_processing_fingerprints=frozenset({"fp-current"}),
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_DEGRADE_INCOMPATIBLE_PROFILE


def test_classify_degrades_true_legacy_before_already_healthy_short_circuit() -> None:
    """Same inventory twice must not seal stale-fingerprint READY rows (#574)."""
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(
        _catalog_row(
            "doc-stale",
            chunk_count=1,
            processing_fingerprint="fp-bare-model-id",
        )
    )
    chunks = (
        _record(
            record_id="id-1",
            source_id="doc-stale",
            embedding_profile=None,
            chunk_sha256=None,
        ),
    )

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=chunks,
        workspace_chunks=chunks,
        current_embedding_profile=PROFILE,
        acceptable_processing_fingerprints=frozenset({"fp-current"}),
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_DEGRADE_INCOMPATIBLE_PROFILE


def test_dry_run_copies_true_legacy_when_processing_fingerprint_matches() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(
        _catalog_row(
            "doc-legacy",
            chunk_count=1,
            processing_fingerprint="fp-current",
        )
    )
    legacy = (
        _record(
            record_id="id-1",
            source_id="doc-legacy",
            embedding_profile=None,
            chunk_sha256=None,
        ),
    )

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
        acceptable_processing_fingerprints=frozenset({"fp-current"}),
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_COPY_MISSING


def test_dry_run_degrades_when_legacy_profiles_are_mixed() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-mixed", chunk_count=2))
    legacy = (
        _record(
            record_id="id-1",
            source_id="doc-mixed",
            chunk_index=0,
            embedding_profile=None,
            chunk_sha256=None,
        ),
        _record(
            record_id="id-2",
            source_id="doc-mixed",
            chunk_index=1,
            embedding_profile=PROFILE,
        ),
    )

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_DEGRADE_UNPROVEN


def test_dry_run_skips_already_degraded_catalog_rows() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(
        _catalog_row("doc-degraded", status=CatalogStatus.DEGRADED, chunk_count=1)
    )
    legacy = (_record(record_id="id-1", source_id="doc-degraded"),)

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_ALREADY_DEGRADED


def test_dry_run_degrades_incompatible_profile() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-old", chunk_count=1))
    legacy = (
        _record(
            record_id="id-1",
            source_id="doc-old",
            embedding_profile=OTHER_PROFILE,
        ),
    )

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_DEGRADE_INCOMPATIBLE_PROFILE


def test_dry_run_degrades_collision_when_workspace_incomplete() -> None:
    """Collisions only apply when a copy is still needed (#574)."""
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-collide", chunk_count=2))
    catalog.upsert(_catalog_row("doc-copy", chunk_count=1))
    workspace = (
        _record(
            record_id="id-collide-0",
            source_id="doc-collide",
            chunk_index=0,
            chunk_sha256="sha-workspace",
        ),
    )
    legacy = (
        _record(
            record_id="id-collide-0",
            source_id="doc-collide",
            chunk_index=0,
            chunk_sha256="sha-legacy",
        ),
        _record(
            record_id="id-collide-1",
            source_id="doc-collide",
            chunk_index=1,
        ),
        _record(record_id="id-copy", source_id="doc-copy"),
    )

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=workspace,
        current_embedding_profile=PROFILE,
    )

    by_id = {row.source_id: row for row in diagnostic.sources}
    assert by_id["doc-collide"].action == MERGE_ACTION_DEGRADE_COLLISION
    assert by_id["doc-copy"].action == MERGE_ACTION_COPY_MISSING


def test_complete_workspace_keeps_already_healthy_despite_stale_legacy() -> None:
    """Post-upgrade / resynced complete workspace must not collide with stale legacy."""
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-ok", chunk_count=1))
    workspace = (
        _record(
            record_id="id-1",
            source_id="doc-ok",
            chunk_sha256="sha-workspace",
            embedding_profile=PROFILE,
        ),
    )
    legacy = (
        _record(
            record_id="id-1",
            source_id="doc-ok",
            chunk_sha256="sha-stale-legacy",
            embedding_profile=PROFILE,
        ),
    )

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=workspace,
        current_embedding_profile=PROFILE,
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_ALREADY_HEALTHY


def test_dry_run_accepts_equivalent_embedding_profile() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-equiv", chunk_count=1))
    equiv = "profile-equivalent"
    legacy = (
        _record(
            record_id="id-1",
            source_id="doc-equiv",
            embedding_profile=equiv,
        ),
    )

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
        acceptable_embedding_profiles=frozenset({PROFILE, equiv}),
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_COPY_MISSING


def test_dry_run_partial_legacy_is_degrade_not_copy() -> None:
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_catalog_row("doc-partial", chunk_count=2))
    legacy = (_record(record_id="id-0", source_id="doc-partial", chunk_index=0),)

    diagnostic = plan_chroma_workspace_merge(
        owner_workspace_id="local",
        catalog=catalog,
        legacy_chunks=legacy,
        workspace_chunks=(),
        current_embedding_profile=PROFILE,
    )

    assert diagnostic.sources[0].action == MERGE_ACTION_DEGRADE_MISSING_LEGACY
