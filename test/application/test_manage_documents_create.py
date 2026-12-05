"""Cycle 4: create-upload allocates UUID and reaches ready."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import pytest

from application.errors import UploadTooLargeError
from application.ingest_knowledge import IngestKnowledge
from application.manage_documents import (
    DuplicateContentError,
    ManageUploadedDocuments,
)
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
    UploadPayload,
    fingerprint_metadata,
    fingerprint_text,
)
from test.document_doubles import (
    UPLOAD_PROFILE,
    upload_profile,
    FixedClock,
    FixedIdFactory,
    InMemoryDocumentCatalog,
    InMemoryUploadBlobStore,
    RecordingExtractor,
)
from test.doubles import InMemoryVectorStore, StubEmbeddingModel

CONTENT = "abcdefghijklmnopqrstuvwxyz"  # 3 chunks at size 10 / overlap 2
_MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def _document_factory(
    payload: UploadPayload, reference: SourceReference
) -> SourceDocument:
    return SourceDocument(
        SourceMetadata(
            reference,
            title=payload.file_name.rsplit(".", 1)[0],
            provider="upload",
            content_format="markdown",
            extra={"file_name": payload.file_name},
        ),
        CONTENT,
    )


def _use_case(
    catalog: InMemoryDocumentCatalog,
    *,
    ids: FixedIdFactory | None = None,
    clock: FixedClock | None = None,
    extractor: RecordingExtractor | None = None,
    store: InMemoryVectorStore | None = None,
) -> ManageUploadedDocuments:
    store = store or InMemoryVectorStore()
    ingest = IngestKnowledge(
        StubEmbeddingModel(),
        store,
        chunk_size=10,
        chunk_overlap=2,
        embedding_profile="test-profile",
    )
    return ManageUploadedDocuments(
        catalog=catalog,
        blob_store=InMemoryUploadBlobStore(),
        extractor=extractor
        or RecordingExtractor(document_factory=_document_factory),
        ingest_factory=lambda: ingest,
        vector_store_factory=lambda: store,
        new_source_id=ids or FixedIdFactory("11111111-1111-1111-1111-111111111111"),
        now=clock
        or FixedClock(datetime(2026, 8, 28, 12, 0, tzinfo=UTC)),
        max_upload_bytes=_MAX_UPLOAD_BYTES,
        processing_profile_factory=upload_profile,
    )


def test_create_persists_application_generated_uuid() -> None:
    catalog = InMemoryDocumentCatalog()
    result = _use_case(
        catalog,
        ids=FixedIdFactory("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"),
    ).create(UploadPayload(file_name="guide.md", content=b"# Guide\n")).document

    assert result.reference.source_id == "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    assert result.reference.source_type == SourceType.KNOWLEDGE_DOCUMENT
    assert result.status is CatalogStatus.READY
    assert result.chunk_count == 3
    assert catalog.get(result.reference) == result


def test_create_sets_matching_timezone_aware_created_and_updated_at() -> None:
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    stamp = datetime(2026, 8, 28, 12, 0, tzinfo=UTC)
    result = _use_case(
        catalog,
        clock=FixedClock(stamp),
        store=store,
    ).create(UploadPayload(file_name="guide.md", content=b"# Guide\n")).document

    assert result.created_at == stamp
    assert result.updated_at == stamp
    assert result.created_at.tzinfo is not None
    chunks = store.list_source_chunks(result.reference).chunks
    assert chunks
    for chunk in chunks:
        assert chunk.metadata.created_at == stamp
        assert chunk.metadata.updated_at == stamp


def test_two_creates_with_same_filename_get_distinct_ids() -> None:
    catalog = InMemoryDocumentCatalog()
    use_case = _use_case(
        catalog,
        ids=FixedIdFactory("id-1", "id-2"),
        clock=FixedClock(
            datetime(2026, 8, 28, 12, 0, tzinfo=UTC),
            datetime(2026, 8, 28, 12, 1, tzinfo=UTC),
            datetime(2026, 8, 28, 12, 2, tzinfo=UTC),
            datetime(2026, 8, 28, 12, 3, tzinfo=UTC),
        ),
    )
    first = use_case.create(
        UploadPayload(file_name="guide.md", content=b"a"),
        on_duplicate="keep_separate",
    ).document
    second = use_case.create(
        UploadPayload(file_name="guide.md", content=b"b"),
        on_duplicate="keep_separate",
    ).document

    assert first.reference.source_id == "id-1"
    assert second.reference.source_id == "id-2"
    assert first.file_name == second.file_name == "guide.md"
    assert len(catalog.all()) == 2


def test_create_observes_pending_then_ready_transitions() -> None:
    catalog = InMemoryDocumentCatalog()
    statuses: list[CatalogStatus] = []

    class TrackingCatalog(InMemoryDocumentCatalog):
        def upsert(self, document):  # type: ignore[no-untyped-def]
            statuses.append(document.status)
            super().upsert(document)

    tracking = TrackingCatalog()
    result = _use_case(tracking).create(
        UploadPayload(file_name="guide.md", content=b"# Guide\n")
    ).document

    assert statuses == [CatalogStatus.PENDING, CatalogStatus.READY]
    assert result.status is CatalogStatus.READY


def test_oversized_create_is_rejected_before_extract_or_catalog() -> None:
    catalog = InMemoryDocumentCatalog()
    extractor = RecordingExtractor(document_factory=_document_factory)
    limit = 16
    use_case = ManageUploadedDocuments(
        catalog=catalog,
        blob_store=InMemoryUploadBlobStore(),
        extractor=extractor,
        ingest_factory=lambda: IngestKnowledge(
            StubEmbeddingModel(),
            InMemoryVectorStore(),
            chunk_size=10,
            chunk_overlap=2,
        embedding_profile="test-profile",
    ),
        vector_store_factory=lambda: InMemoryVectorStore(),
        new_source_id=FixedIdFactory("id-oversized"),
        now=FixedClock(datetime(2026, 8, 28, 12, 0, tzinfo=UTC)),
        max_upload_bytes=limit,
        processing_profile_factory=upload_profile,
    )

    with pytest.raises(UploadTooLargeError, match="at most 16 bytes") as raised:
        use_case.create(
            UploadPayload(file_name="big.md", content=b"x" * (limit + 1))
        )

    assert raised.value.limit_bytes == limit
    assert raised.value.actual_bytes == limit + 1
    assert extractor.calls == []
    assert len(catalog.all()) == 0


def test_list_includes_google_drive_catalog_rows() -> None:
    catalog = InMemoryDocumentCatalog()
    uploaded = _use_case(catalog).create(
        UploadPayload(file_name="guide.md", content=b"# Guide\n")
    ).document
    drive = CatalogDocument(
        reference=SourceReference("drive-file-1", SourceType.GOOGLE_DRIVE),
        file_name="notes.md",
        title="notes",
        content_format="markdown",
        status=CatalogStatus.READY,
        created_at=datetime(2026, 8, 28, 12, 0, tzinfo=UTC),
        updated_at=datetime(2026, 8, 28, 12, 0, tzinfo=UTC),
        chunk_count=2,
        error=None,
        revision="1",
    )
    seed = CatalogDocument(
        reference=SourceReference("US-1", "user_story"),
        file_name="story.md",
        title="story",
        content_format="markdown",
        status=CatalogStatus.READY,
        created_at=datetime(2026, 8, 28, 12, 0, tzinfo=UTC),
        updated_at=datetime(2026, 8, 28, 12, 0, tzinfo=UTC),
        chunk_count=1,
        error=None,
    )
    catalog.upsert(drive)
    catalog.upsert(seed)
    listed = _use_case(catalog).list()
    assert listed == (uploaded, drive)


def test_create_ready_stores_blob() -> None:
    catalog = InMemoryDocumentCatalog()
    blob_store = InMemoryUploadBlobStore()
    store = InMemoryVectorStore()
    payload = UploadPayload(file_name="guide.md", content=b"# Guide\n")
    use_case = ManageUploadedDocuments(
        catalog=catalog,
        blob_store=blob_store,
        extractor=RecordingExtractor(document_factory=_document_factory),
        ingest_factory=lambda: IngestKnowledge(
            StubEmbeddingModel(),
            store,
            chunk_size=10,
            chunk_overlap=2,
        embedding_profile="test-profile",
    ),
        vector_store_factory=lambda: store,
        new_source_id=FixedIdFactory("blob-ready"),
        now=FixedClock(datetime(2026, 8, 28, 12, 0, tzinfo=UTC)),
        max_upload_bytes=_MAX_UPLOAD_BYTES,
        processing_profile_factory=upload_profile,
    )

    created = use_case.create(payload).document

    assert blob_store.get(created.reference) == payload
    assert use_case.get_content(created.reference) == payload


def test_create_ready_blob_put_failure_degrades_without_raising() -> None:
    catalog = InMemoryDocumentCatalog()
    blob_store = InMemoryUploadBlobStore()
    blob_store.fail_on_put = True
    store = InMemoryVectorStore()
    use_case = ManageUploadedDocuments(
        catalog=catalog,
        blob_store=blob_store,
        extractor=RecordingExtractor(document_factory=_document_factory),
        ingest_factory=lambda: IngestKnowledge(
            StubEmbeddingModel(),
            store,
            chunk_size=10,
            chunk_overlap=2,
        embedding_profile="test-profile",
    ),
        vector_store_factory=lambda: store,
        new_source_id=FixedIdFactory("blob-put-fail"),
        now=FixedClock(datetime(2026, 8, 28, 12, 0, tzinfo=UTC)),
        max_upload_bytes=_MAX_UPLOAD_BYTES,
        processing_profile_factory=upload_profile,
    )

    created = use_case.create(
        UploadPayload(file_name="guide.md", content=b"# Guide\n")
    ).document

    assert created.status is CatalogStatus.READY
    assert created.error == "document ingested but original bytes could not be stored"
    assert store.records
    assert blob_store.get(created.reference) is None


def test_create_ready_row_stores_fingerprints() -> None:
    catalog = InMemoryDocumentCatalog()
    payload = UploadPayload(file_name="guide.md", content=b"x")

    ready = _use_case(catalog).create(payload).document

    reference = ready.reference
    expected_metadata = _document_factory(payload, reference).metadata
    assert ready.content_fingerprint == fingerprint_text(CONTENT)
    assert ready.metadata_fingerprint == fingerprint_metadata(expected_metadata)
    assert ready.processing_fingerprint == UPLOAD_PROFILE.fingerprint
    assert ready.provider_content_hash == hashlib.sha256(payload.content).hexdigest()
    assert catalog.get(reference) == ready


def test_create_reject_same_raw_bytes_skips_extract_and_persists_nothing() -> None:
    catalog = InMemoryDocumentCatalog()
    blob_store = InMemoryUploadBlobStore()
    store = InMemoryVectorStore()
    payload = UploadPayload(file_name="guide.md", content=b"# Guide\n")
    first = _use_case(
        catalog,
        ids=FixedIdFactory("first-id"),
        store=store,
    ).create(payload)
    first_document = first.document
    extractor = RecordingExtractor(document_factory=_document_factory)
    use_case = ManageUploadedDocuments(
        catalog=catalog,
        blob_store=blob_store,
        extractor=extractor,
        ingest_factory=lambda: IngestKnowledge(
            StubEmbeddingModel(),
            store,
            chunk_size=10,
            chunk_overlap=2,
        embedding_profile="test-profile",
    ),
        vector_store_factory=lambda: store,
        new_source_id=FixedIdFactory("second-id"),
        now=FixedClock(datetime(2026, 8, 28, 12, 1, tzinfo=UTC)),
        max_upload_bytes=_MAX_UPLOAD_BYTES,
        processing_profile_factory=upload_profile,
    )
    embed_calls_before = store.embed_calls if hasattr(store, "embed_calls") else None

    with pytest.raises(DuplicateContentError) as raised:
        use_case.create(payload)

    assert extractor.calls == []
    assert len(catalog.all()) == 1
    assert catalog.get(first_document.reference) == first_document
    assert blob_store.records == {}
    assert len(raised.value.candidates) == 1
    candidate = raised.value.candidates[0]
    assert candidate.reference == first_document.reference
    assert candidate.file_name == "guide.md"
    assert candidate.updated_at == first_document.updated_at


def test_create_reject_same_text_fingerprint_includes_drive_candidate() -> None:
    catalog = InMemoryDocumentCatalog()
    stamp = datetime(2026, 8, 28, 12, 0, tzinfo=UTC)
    drive = CatalogDocument(
        reference=SourceReference("drive-file-1", SourceType.GOOGLE_DRIVE),
        file_name="notes.md",
        title="notes",
        content_format="markdown",
        status=CatalogStatus.READY,
        created_at=stamp,
        updated_at=stamp,
        chunk_count=2,
        error=None,
        content_fingerprint=fingerprint_text(CONTENT),
        provider_content_hash="md5-not-sha",
    )
    catalog.upsert(drive)
    extractor = RecordingExtractor(document_factory=_document_factory)
    store = InMemoryVectorStore()
    use_case = ManageUploadedDocuments(
        catalog=catalog,
        blob_store=InMemoryUploadBlobStore(),
        extractor=extractor,
        ingest_factory=lambda: IngestKnowledge(
            StubEmbeddingModel(),
            store,
            chunk_size=10,
            chunk_overlap=2,
        embedding_profile="test-profile",
    ),
        vector_store_factory=lambda: store,
        new_source_id=FixedIdFactory("upload-id"),
        now=FixedClock(stamp),
        max_upload_bytes=_MAX_UPLOAD_BYTES,
        processing_profile_factory=upload_profile,
    )

    with pytest.raises(DuplicateContentError) as raised:
        use_case.create(UploadPayload(file_name="guide.md", content=b"# Guide\n"))

    assert len(extractor.calls) == 1
    assert catalog.all() == (drive,)
    assert raised.value.candidates[0].reference == drive.reference
    assert store.records == {}


def test_create_keep_separate_persists_new_identity_without_changing_existing() -> None:
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    payload = UploadPayload(file_name="guide.md", content=b"# Guide\n")
    first = _use_case(
        catalog,
        ids=FixedIdFactory("first-id"),
        store=store,
    ).create(payload).document

    second = _use_case(
        catalog,
        ids=FixedIdFactory("second-id"),
        clock=FixedClock(datetime(2026, 8, 28, 12, 1, tzinfo=UTC)),
        store=store,
    ).create(payload, on_duplicate="keep_separate")

    assert second.document.reference.source_id == "second-id"
    assert catalog.get(first.reference) == first
    assert catalog.get(second.document.reference) == second.document
    assert len(catalog.all()) == 2


def test_create_rejects_same_name_upload_as_version_candidates() -> None:
    from application.manage_documents import VersionCandidateError

    catalog = InMemoryDocumentCatalog()
    stamp = datetime(2026, 8, 28, 12, 0, tzinfo=UTC)
    existing_upload = _use_case(
        catalog,
        ids=FixedIdFactory("existing-upload"),
        clock=FixedClock(stamp),
    ).create(
        UploadPayload(file_name="guide.md", content=b"original"),
        on_duplicate="keep_separate",
    ).document
    drive = CatalogDocument(
        reference=SourceReference("drive-file-1", SourceType.GOOGLE_DRIVE),
        file_name="guide.md",
        title="drive",
        content_format="markdown",
        status=CatalogStatus.READY,
        created_at=stamp,
        updated_at=stamp,
        chunk_count=1,
        error=None,
        content_fingerprint="drive-different-fp",
    )
    catalog.upsert(drive)

    def _other_content(
        payload: UploadPayload, reference: SourceReference
    ) -> SourceDocument:
        return SourceDocument(
            SourceMetadata(
                reference,
                title="guide",
                provider="upload",
                content_format="markdown",
                extra={"file_name": payload.file_name},
            ),
            "completely different extracted text for versions hint",
        )

    use_case = _use_case(
        catalog,
        ids=FixedIdFactory("new-upload"),
        clock=FixedClock(datetime(2026, 8, 28, 12, 1, tzinfo=UTC)),
        extractor=RecordingExtractor(document_factory=_other_content),
    )
    with pytest.raises(VersionCandidateError) as raised:
        use_case.create(
            UploadPayload(file_name="path/guide.md", content=b"changed-bytes")
        )

    assert [c.reference for c in raised.value.candidates] == [
        existing_upload.reference
    ]
    assert drive.reference not in {
        candidate.reference for candidate in raised.value.candidates
    }
    assert catalog.get(SourceReference("new-upload", SourceType.KNOWLEDGE_DOCUMENT)) is None


def test_create_keep_separate_skips_version_candidates() -> None:
    catalog = InMemoryDocumentCatalog()
    stamp = datetime(2026, 8, 28, 12, 0, tzinfo=UTC)
    _use_case(
        catalog,
        ids=FixedIdFactory("existing-upload"),
        clock=FixedClock(stamp),
    ).create(
        UploadPayload(file_name="guide.md", content=b"original"),
        on_duplicate="keep_separate",
    )

    def _other_content(
        payload: UploadPayload, reference: SourceReference
    ) -> SourceDocument:
        return SourceDocument(
            SourceMetadata(
                reference,
                title="guide",
                provider="upload",
                content_format="markdown",
                extra={"file_name": payload.file_name},
            ),
            "completely different extracted text for keep separate",
        )

    result = _use_case(
        catalog,
        ids=FixedIdFactory("new-upload"),
        clock=FixedClock(datetime(2026, 8, 28, 12, 1, tzinfo=UTC)),
        extractor=RecordingExtractor(document_factory=_other_content),
    ).create(
        UploadPayload(file_name="guide.md", content=b"changed-bytes"),
        on_duplicate="keep_separate",
    )

    assert result.document.reference.source_id == "new-upload"
    assert len(catalog.all()) == 2
