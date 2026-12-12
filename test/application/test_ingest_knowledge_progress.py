"""IngestKnowledge reports chunking/embedding/indexing only when entered (ADR 0019 §4)."""

from __future__ import annotations

import pytest

from application.contracts import IngestRequest
from application.ingest_knowledge import IngestFailure, IngestKnowledge
from application.progress.reporting import clear_active_operation
from composition.progress.vocabulary import CONNECTOR_SYNC, DOCUMENT_INGEST
from domain.knowledge import SourceDocument, SourceMetadata, SourceReference, SourceType
from domain.progress import OperationStatus
from test.application.progress.recording import (
    OP,
    OWNER,
    RecordingProgressStore,
    default_lifecycle,
    dedupe,
)
from test.doubles import InMemoryVectorStore, StubEmbeddingModel

CONTENT = "abcdefghijklmnopqrstuvwxyz"


@pytest.fixture(autouse=True)
def _clean_context() -> None:
    clear_active_operation()
    yield
    clear_active_operation()


def _document(source_id: str = "doc-1") -> SourceDocument:
    return SourceDocument(
        SourceMetadata(
            SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT),
            title="Guide",
            provider="upload",
            content_format="markdown",
        ),
        CONTENT,
    )


def _ingest(store: InMemoryVectorStore, embedding=None) -> IngestKnowledge:
    return IngestKnowledge(
        embedding or StubEmbeddingModel(),
        store,
        chunk_size=10,
        chunk_overlap=2,
        embedding_profile="test-profile",
    )


@pytest.mark.parametrize("kind", [DOCUMENT_INGEST, CONNECTOR_SYNC])
def test_fresh_ingest_reports_chunking_embedding_indexing(kind: str) -> None:
    progress = RecordingProgressStore()
    with default_lifecycle(progress).track(OWNER, kind=kind, operation_id=OP):
        _ingest(InMemoryVectorStore()).execute(IngestRequest(documents=(_document(),)))
    assert dedupe(progress.stages) == ["chunking", "embedding", "indexing"]


def test_fully_cached_ingest_skips_embedding_stage() -> None:
    vectors = InMemoryVectorStore()
    _ingest(vectors).execute(IngestRequest(documents=(_document("doc-1"),)))
    progress = RecordingProgressStore()
    with default_lifecycle(progress).track(OWNER, kind=DOCUMENT_INGEST, operation_id=OP):
        _ingest(vectors).execute(IngestRequest(documents=(_document("doc-2"),)))
    assert dedupe(progress.stages) == ["chunking", "indexing"]


def test_stage_reports_do_not_clobber_outer_counts() -> None:
    from application.progress.reporting import report_stage

    progress = RecordingProgressStore()
    with default_lifecycle(progress).track(OWNER, kind=CONNECTOR_SYNC, operation_id=OP):
        report_stage("syncing_document", processed=1, total=5)
        _ingest(InMemoryVectorStore()).execute(IngestRequest(documents=(_document(),)))
        snapshot = progress.snapshot()
        assert snapshot is not None
        assert snapshot.counts is not None and snapshot.counts.total == 5


def test_embedding_failure_keeps_exception_and_marks_failed() -> None:
    class _BrokenEmbedding(StubEmbeddingModel):
        def embed_documents(self, texts):  # type: ignore[override]
            raise RuntimeError("provider down")

    progress = RecordingProgressStore()
    with pytest.raises(IngestFailure):
        with default_lifecycle(progress).track(OWNER, kind=DOCUMENT_INGEST, operation_id=OP):
            _ingest(InMemoryVectorStore(), _BrokenEmbedding()).execute(
                IngestRequest(documents=(_document(),))
            )
    assert dedupe(progress.stages) == ["chunking", "embedding"]
    snapshot = progress.snapshot()
    assert snapshot is not None and snapshot.status is OperationStatus.FAILED


def test_ingest_without_active_operation_is_unchanged() -> None:
    response = _ingest(InMemoryVectorStore()).execute(IngestRequest(documents=(_document(),)))
    assert response.chunk_count == 3
