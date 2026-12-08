"""Scoped catalog↔workspace vector consistency checks (#574)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from domain.knowledge import CatalogDocument, CatalogStatus, SourceReference
from domain.ports import DocumentCatalog, VectorStore

__all__ = [
    "PublishVerifyFailed",
    "VectorStoreOutOfSync",
    "require_ready_source_vector_sync",
    "require_sources_vector_sync",
    "stored_chunk_count_for",
    "verify_workspace_publish",
]


class PublishVerifyFailed(Exception):
    """Ingest reported success but workspace vectors do not match the count."""

    def __init__(
        self,
        *,
        source_id: str,
        source_type: str,
        expected_chunk_count: int,
        stored_chunk_count: int,
    ) -> None:
        self.source_id = source_id
        self.source_type = source_type
        self.expected_chunk_count = expected_chunk_count
        self.stored_chunk_count = stored_chunk_count
        detail = (
            f"source {source_id!r} ingest reported chunk_count="
            f"{expected_chunk_count} but workspace has {stored_chunk_count} "
            "chunk(s); re-sync or reindex required"
        )
        super().__init__(detail)


def verify_workspace_publish(
    vector_store: VectorStore,
    reference: SourceReference,
    *,
    expected_chunk_count: int,
) -> None:
    """Raise when workspace count does not match the ingest-reported count."""
    stored = stored_chunk_count_for(vector_store, reference)
    if stored != expected_chunk_count:
        raise PublishVerifyFailed(
            source_id=reference.source_id,
            source_type=str(reference.source_type),
            expected_chunk_count=expected_chunk_count,
            stored_chunk_count=stored,
        )


class VectorStoreOutOfSync(Exception):
    """READY catalog row does not match workspace vectors for one source."""

    def __init__(
        self,
        *,
        source_id: str,
        source_type: str,
        detail: str | None = None,
    ) -> None:
        self.source_id = source_id
        self.source_type = source_type
        self.detail = detail or (
            "catalog READY chunk_count does not match workspace vectors; "
            "re-sync or reindex the source"
        )
        super().__init__(self.detail)


def require_ready_source_vector_sync(
    document: CatalogDocument,
    *,
    stored_chunk_count: int,
) -> None:
    """Raise when a READY row with ``chunk_count > 0`` is empty or mismatched.

    ``chunk_count == 0`` is a legitimate empty source and never raises.
    Non-READY rows are not checked here (operators already see DEGRADED/PENDING).
    """
    if document.status is not CatalogStatus.READY:
        return
    expected = document.chunk_count
    if expected == 0:
        return
    if stored_chunk_count != expected:
        raise VectorStoreOutOfSync(
            source_id=document.reference.source_id,
            source_type=str(document.reference.source_type),
            detail=(
                f"source {document.reference.source_id!r} catalog chunk_count="
                f"{expected} but workspace has {stored_chunk_count} chunk(s)"
            ),
        )


def stored_chunk_count_for(
    vector_store: VectorStore, reference: SourceReference
) -> int:
    """Return how many chunks the workspace store holds for *reference*."""
    page = vector_store.list_source_chunks(reference)
    return len(page.chunks)


def require_sources_vector_sync(
    catalog: DocumentCatalog,
    vector_store: VectorStore,
    references: Iterable[SourceReference],
) -> None:
    """Fail closed for each requested READY source that is out of sync.

    Unrelated catalog sources are never inspected. Missing catalog rows are
    skipped (retrieve hits without a catalog row are not this guard's concern).
    """
    seen: set[tuple[str, str]] = set()
    for reference in references:
        key = (str(reference.source_type), reference.source_id)
        if key in seen:
            continue
        seen.add(key)
        document = catalog.get(reference)
        if document is None:
            continue
        require_ready_source_vector_sync(
            document,
            stored_chunk_count=stored_chunk_count_for(vector_store, reference),
        )
