"""READY transitions verify workspace publish before committing (#574 S7)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from application.contracts import IngestRequest, IngestResponse
from application.contracts import ConnectorSyncStatus
from application.manage_documents import ManageUploadedDocuments
from application.sync_connector import SyncConnectorDocuments
from application.sync.vector_store_consistency import PublishVerifyFailed
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ConnectorDocument,
    DocumentChunk,
    EmbeddedChunk,
    ProcessingProfile,
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
    UploadPayload,
)
from test.document_doubles import (
    FixedClock,
    FixedIdFactory,
    InMemoryDocumentCatalog,
    InMemoryUploadBlobStore,
    upload_profile,
)
from test.doubles import InMemoryVectorStore, vector_for

_NOW = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)
_MAX = 5 * 1024 * 1024
_PROFILE = ProcessingProfile(
    chunker_version="1",
    chunk_size=10,
    chunk_overlap=2,
    embedding_model="test-embedding",
)


class _Extractor:
    def extract(self, payload: UploadPayload, *, reference: SourceReference) -> SourceDocument:
        return SourceDocument(
            metadata=SourceMetadata(
                reference,
                title=Path(payload.file_name).stem,
                provider="upload",
                content_format="text/plain",
                extra={"file_name": payload.file_name},
            ),
            content=payload.content.decode("utf-8", errors="replace"),
        )


class _CountingIngest:
    """Reports chunk_count that can disagree with the store."""

    def __init__(
        self,
        store: InMemoryVectorStore,
        *,
        reported_count: int,
        write_count: int,
    ) -> None:
        self._store = store
        self._reported = reported_count
        self._write = write_count

    def execute(self, request: IngestRequest) -> IngestResponse:
        document = request.documents[0]
        reference = document.metadata.reference
        self._store.delete_source(reference)
        if self._write > 0:
            self._store.upsert(
                [
                    EmbeddedChunk(
                        chunk=DocumentChunk(
                            metadata=document.metadata,
                            index=i,
                            content=f"{document.content}-{i}",
                        ),
                        vector=vector_for(f"{document.content}-{i}"),
                    )
                    for i in range(self._write)
                ]
            )
        return IngestResponse(
            accepted_ids=(reference.source_id,),
            chunk_count=self._reported,
            chunks_embedded=self._reported,
            chunks_reused=0,
        )


def _manage(
    catalog: InMemoryDocumentCatalog,
    store: InMemoryVectorStore,
    ingest: object,
    *,
    source_id: str = "doc-new",
) -> ManageUploadedDocuments:
    return ManageUploadedDocuments(
        catalog=catalog,
        extractor=_Extractor(),
        ingest_factory=lambda: ingest,  # type: ignore[arg-type, return-value]
        vector_store_factory=lambda: store,
        blob_store=InMemoryUploadBlobStore(),
        max_upload_bytes=_MAX,
        processing_profile_factory=upload_profile,
        now=FixedClock(_NOW),
        new_source_id=FixedIdFactory(source_id),
    )


def test_create_mismatched_publish_lands_degraded_not_ready() -> None:
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    ingest = _CountingIngest(store, reported_count=3, write_count=1)
    use_case = _manage(catalog, store, ingest)

    with pytest.raises(PublishVerifyFailed):
        use_case.create(UploadPayload(file_name="a.txt", content=b"hello world"))

    row = catalog.get(SourceReference("doc-new", SourceType.KNOWLEDGE_DOCUMENT))
    assert row is not None
    assert row.status is CatalogStatus.DEGRADED


def test_create_matching_publish_commits_ready() -> None:
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    ingest = _CountingIngest(store, reported_count=2, write_count=2)
    use_case = _manage(catalog, store, ingest)

    result = use_case.create(UploadPayload(file_name="a.txt", content=b"hello world"))

    assert result.document.status is CatalogStatus.READY
    assert result.document.chunk_count == 2


def test_replace_mismatched_publish_does_not_leave_false_ready() -> None:
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    reference = SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT)
    previous = CatalogDocument(
        reference=reference,
        file_name="a.txt",
        title="a",
        content_format="text/plain",
        status=CatalogStatus.READY,
        created_at=_NOW,
        updated_at=_NOW,
        chunk_count=1,
        error=None,
        content_fingerprint="old-fp",
        processing_fingerprint=upload_profile().fingerprint,
    )
    catalog.upsert(previous)
    store.upsert(
        [
            EmbeddedChunk(
                chunk=DocumentChunk(
                    metadata=SourceMetadata(
                        reference, title="a", content_format="text/plain"
                    ),
                    index=0,
                    content="old",
                ),
                vector=vector_for("old"),
            )
        ]
    )
    # Ingest deletes previous vectors and writes nothing while reporting 2.
    ingest = _CountingIngest(store, reported_count=2, write_count=0)
    use_case = _manage(catalog, store, ingest, source_id="unused")

    with pytest.raises(PublishVerifyFailed):
        use_case.update_document_version(
            reference, UploadPayload(file_name="a.txt", content=b"brand new content")
        )

    row = catalog.get(reference)
    assert row is not None
    assert row.status is CatalogStatus.DEGRADED


class _RecordingConnector:
    def __init__(self, documents: tuple[ConnectorDocument, ...], sources: dict[str, SourceDocument]) -> None:
        self.documents = documents
        self.sources = sources

    def list_documents(self) -> tuple[ConnectorDocument, ...]:
        return self.documents

    def fetch_document(self, document: ConnectorDocument) -> SourceDocument:
        return self.sources[document.source_id]


def test_sync_mismatched_publish_lands_degraded_not_ready() -> None:
    listed = ConnectorDocument(
        reference=SourceReference("file-1", SourceType.GOOGLE_DRIVE),
        file_name="guide.md",
        revision="1",
    )
    source = SourceDocument(
        metadata=SourceMetadata(
            listed.reference,
            title="guide",
            content_format="text/plain",
        ),
        content="hello sync content",
    )
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    ingest = _CountingIngest(store, reported_count=3, write_count=1)
    use_case = SyncConnectorDocuments(
        connector=_RecordingConnector((listed,), {listed.source_id: source}),
        catalog=catalog,
        ingest_factory=lambda: ingest,  # type: ignore[arg-type, return-value]
        now=FixedClock(_NOW),
        processing_profile=_PROFILE,
        vector_store_factory=lambda: store,
    )

    response = use_case.execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    row = catalog.get(listed.reference)
    assert row is not None
    assert row.status is CatalogStatus.DEGRADED


def test_sync_matching_publish_commits_ready() -> None:
    listed = ConnectorDocument(
        reference=SourceReference("file-2", SourceType.GOOGLE_DRIVE),
        file_name="guide.md",
        revision="1",
    )
    source = SourceDocument(
        metadata=SourceMetadata(
            listed.reference,
            title="guide",
            content_format="text/plain",
        ),
        content="hello sync content",
    )
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    ingest = _CountingIngest(store, reported_count=2, write_count=2)
    use_case = SyncConnectorDocuments(
        connector=_RecordingConnector((listed,), {listed.source_id: source}),
        catalog=catalog,
        ingest_factory=lambda: ingest,  # type: ignore[arg-type, return-value]
        now=FixedClock(_NOW),
        processing_profile=_PROFILE,
        vector_store_factory=lambda: store,
    )

    response = use_case.execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.INGESTED
    row = catalog.get(listed.reference)
    assert row is not None
    assert row.status is CatalogStatus.READY
    assert row.chunk_count == 2
