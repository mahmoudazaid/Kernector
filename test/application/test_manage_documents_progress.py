"""Upload create/version stages for document_ingest (ADR 0019 §4)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from application.ingest_knowledge import IngestKnowledge
from application.manage_documents import DuplicateContentError, ManageUploadedDocuments
from application.progress.reporting import clear_active_operation
from composition.progress.vocabulary import DOCUMENT_INGEST
from domain.knowledge import (
    SourceDocument,
    SourceMetadata,
    SourceReference,
    UploadPayload,
)
from domain.progress import OperationStatus
from test.application.progress.recording import (
    OP,
    OWNER,
    RecordingProgressStore,
    default_lifecycle,
    dedupe,
)
from test.document_doubles import (
    FixedClock,
    FixedIdFactory,
    InMemoryDocumentCatalog,
    InMemoryUploadBlobStore,
    RecordingExtractor,
    upload_profile,
)
from test.doubles import InMemoryVectorStore, StubEmbeddingModel

CONTENT = "abcdefghijklmnopqrstuvwxyz"


@pytest.fixture(autouse=True)
def _clean_context() -> None:
    clear_active_operation()
    yield
    clear_active_operation()


def _factory(content: str = CONTENT):
    def build(payload: UploadPayload, reference: SourceReference) -> SourceDocument:
        return SourceDocument(
            SourceMetadata(
                reference,
                title=payload.file_name.rsplit(".", 1)[0],
                provider="upload",
                content_format="markdown",
                extra={"file_name": payload.file_name},
            ),
            content,
        )

    return build


def _use_case(
    catalog: InMemoryDocumentCatalog,
    *,
    content: str = CONTENT,
    ids: str = "11111111-1111-1111-1111-111111111111",
    store: InMemoryVectorStore | None = None,
) -> ManageUploadedDocuments:
    store = store if store is not None else InMemoryVectorStore()
    ingest = IngestKnowledge(
        StubEmbeddingModel(), store, chunk_size=10, chunk_overlap=2, embedding_profile="test-profile"
    )
    return ManageUploadedDocuments(
        catalog=catalog,
        blob_store=InMemoryUploadBlobStore(),
        extractor=RecordingExtractor(document_factory=_factory(content)),
        ingest_factory=lambda: ingest,
        vector_store_factory=lambda: store,
        new_source_id=FixedIdFactory(ids),
        now=FixedClock(datetime(2026, 12, 11, 12, 0, tzinfo=UTC)),
        max_upload_bytes=5 * 1024 * 1024,
        processing_profile_factory=upload_profile,
    )


def test_create_reports_full_ingest_stage_sequence() -> None:
    progress = RecordingProgressStore()
    with default_lifecycle(progress).track(OWNER, kind=DOCUMENT_INGEST, operation_id=OP):
        _use_case(InMemoryDocumentCatalog()).create(UploadPayload("guide.md", b"# Guide\n"))
    assert dedupe(progress.stages) == [
        "validating",
        "parsing",
        "chunking",
        "embedding",
        "indexing",
        "finalizing",
    ]
    snapshot = progress.snapshot()
    assert snapshot is not None and snapshot.status is OperationStatus.SUCCEEDED


def test_version_update_reports_full_stage_sequence() -> None:
    catalog = InMemoryDocumentCatalog()
    created = _use_case(catalog).create(UploadPayload("guide.md", b"# Guide\n")).document
    progress = RecordingProgressStore()
    with default_lifecycle(progress).track(
        OWNER, kind=DOCUMENT_INGEST, operation_id=OP, subject=created.reference.source_id
    ):
        _use_case(catalog, content=CONTENT + " changed").update_document_version(
            created.reference, UploadPayload("guide.md", b"# Guide v2\n")
        )
    assert dedupe(progress.stages) == [
        "validating",
        "parsing",
        "chunking",
        "embedding",
        "indexing",
        "finalizing",
    ]


def test_metadata_only_version_skips_ingest_stages() -> None:
    catalog = InMemoryDocumentCatalog()
    vectors = InMemoryVectorStore()
    created = (
        _use_case(catalog, store=vectors)
        .create(UploadPayload("guide.md", b"# Guide\n"))
        .document
    )
    progress = RecordingProgressStore()
    with default_lifecycle(progress).track(OWNER, kind=DOCUMENT_INGEST, operation_id=OP):
        _use_case(catalog, store=vectors).update_document_version(
            created.reference, UploadPayload("renamed.md", b"# Guide\n")
        )
    assert dedupe(progress.stages) == ["validating", "parsing", "finalizing"]


def test_duplicate_rejection_fails_progress_with_invalid_request() -> None:
    catalog = InMemoryDocumentCatalog()
    _use_case(catalog).create(UploadPayload("guide.md", b"# Guide\n"))
    progress = RecordingProgressStore()
    with pytest.raises(DuplicateContentError):
        with default_lifecycle(progress).track(OWNER, kind=DOCUMENT_INGEST, operation_id=OP):
            _use_case(catalog, ids="22222222-2222-2222-2222-222222222222").create(
                UploadPayload("other.md", b"# Guide\n")
            )
    assert progress.stages == ["validating"]
    snapshot = progress.snapshot()
    assert snapshot is not None
    assert snapshot.status is OperationStatus.FAILED
    assert snapshot.error_code == "invalid_request"
