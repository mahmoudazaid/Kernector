"""Hit-scoped VectorStoreOutOfSync on retrieve (#574 S6)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from application.contracts import RetrieveRequest
from application.retrieve_knowledge import RetrieveKnowledge
from application.sync.vector_store_consistency import (
    VectorStoreOutOfSync,
    require_sources_vector_sync,
)
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    DocumentChunk,
    EmbeddedChunk,
    ScoredChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from test.document_doubles import InMemoryDocumentCatalog
from test.doubles import InMemoryVectorStore, StubEmbeddingModel, vector_for

_NOW = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)


def _ref(source_id: str) -> SourceReference:
    return SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT)


def _row(reference: SourceReference, *, chunk_count: int) -> CatalogDocument:
    return CatalogDocument(
        reference=reference,
        file_name=f"{reference.source_id}.txt",
        title=reference.source_id,
        content_format="text/plain",
        status=CatalogStatus.READY,
        created_at=_NOW,
        updated_at=_NOW,
        chunk_count=chunk_count,
        error=None,
    )


def _chunk(reference: SourceReference, content: str) -> DocumentChunk:
    return DocumentChunk(
        metadata=SourceMetadata(reference, title=content),
        index=0,
        content=content,
    )


def test_retrieve_hit_on_inconsistent_source_raises() -> None:
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    broken = _ref("broken")
    catalog.upsert(_row(broken, chunk_count=3))
    store.upsert(
        [
            EmbeddedChunk(
                chunk=_chunk(broken, "partial"),
                vector=vector_for("partial"),
            )
        ]
    )
    retrieve = RetrieveKnowledge(
        StubEmbeddingModel(),
        store,
        max_input_length=8_000,
        verify_hit_sources=lambda refs: require_sources_vector_sync(
            catalog, store, refs
        ),
    )

    with pytest.raises(VectorStoreOutOfSync):
        retrieve.execute(RetrieveRequest(query="partial", retrieval_limit=5))


def test_retrieve_healthy_hit_while_other_source_inconsistent_succeeds() -> None:
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    healthy = _ref("healthy")
    broken = _ref("broken")
    catalog.upsert(_row(healthy, chunk_count=1))
    catalog.upsert(_row(broken, chunk_count=9))
    store.upsert(
        [
            EmbeddedChunk(
                chunk=_chunk(healthy, "alpha unique phrase"),
                vector=vector_for("alpha unique phrase"),
            )
        ]
    )
    retrieve = RetrieveKnowledge(
        StubEmbeddingModel(),
        store,
        max_input_length=8_000,
        verify_hit_sources=lambda refs: require_sources_vector_sync(
            catalog, store, refs
        ),
    )

    response = retrieve.execute(
        RetrieveRequest(query="alpha unique phrase", retrieval_limit=5)
    )

    assert len(response.hits) >= 1
    assert response.hits[0].chunk.reference.source_id == "healthy"


def test_retrieve_no_hits_does_not_scan_unrelated_inconsistent_source() -> None:
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    broken = _ref("broken")
    catalog.upsert(_row(broken, chunk_count=4))
    # Empty store → no hits; broken READY never inspected.
    retrieve = RetrieveKnowledge(
        StubEmbeddingModel(),
        store,
        max_input_length=8_000,
        verify_hit_sources=lambda refs: require_sources_vector_sync(
            catalog, store, refs
        ),
    )

    response = retrieve.execute(
        RetrieveRequest(query="nothing matches this", retrieval_limit=5)
    )

    assert response.hits == ()


def test_problem_from_exception_maps_vector_store_out_of_sync() -> None:
    from presentation.http.errors import problem_from_exception

    problem = problem_from_exception(
        VectorStoreOutOfSync(source_id="doc-1", source_type="knowledge_document")
    )

    assert problem.status == 409
    assert problem.code == "vector_store_out_of_sync"
    assert problem.type.endswith("/vector_store_out_of_sync")
