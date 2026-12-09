"""Connector synchronization: skip, replace, isolate failures, recover catalog."""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

from application.contracts import (
    ConnectorSyncStatus,
    IngestRequest,
    IngestResponse,
)
from application.errors import ApplicationValidationError
from application.ingest_knowledge import IngestFailure, IngestKnowledge
from application.sync_connector import SyncConnectorDocuments
from domain.errors import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorTimeoutError,
    ConnectorUnavailableError,
    VectorStoreError,
)
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ConnectorDocument,
    DocumentChunk,
    EmbeddedChunk,
    ProcessingProfile,
    SourceDocument,
    SourceIdentity,
    SourceMetadata,
    SourceReference,
    SourceType,
    fingerprint_metadata,
    fingerprint_text,
)
from infrastructure.vectorstore.dual_write import DualWriteVectorStore
from test.document_doubles import (
    FixedClock,
    InMemoryDocumentCatalog,
    InMemorySourceIdentityStore,
)
from test.doubles import (
    InMemoryLexicalIndex,
    InMemoryVectorStore,
    StubEmbeddingModel,
)
from test.log_record import flatten_log_record, operation_records

NOW = datetime(2026, 9, 8, 12, 0, tzinfo=UTC)
CONTENT = "abcdefghijklmnopqrstuvwxyz"
SECRET = "DRIVE-SECRET-TOKEN-LEAK"
PROFILE = ProcessingProfile(
    chunker_version="1",
    chunk_size=10,
    chunk_overlap=2,
    embedding_model="test-embedding",
)
OTHER_PROFILE_FP = ProcessingProfile(
    chunker_version="1",
    chunk_size=20,
    chunk_overlap=2,
    embedding_model="test-embedding",
).fingerprint


def _reference(source_id: str = "file-1") -> SourceReference:
    return SourceReference(source_id, SourceType.GOOGLE_DRIVE)


def _listed(
    source_id: str = "file-1",
    *,
    file_name: str = "guide.md",
    revision: str = "1",
    content_hash: str | None = None,
) -> ConnectorDocument:
    return ConnectorDocument(
        reference=_reference(source_id),
        file_name=file_name,
        revision=revision,
        content_hash=content_hash,
    )


def _source(
    document: ConnectorDocument,
    *,
    content: str = CONTENT,
) -> SourceDocument:
    return SourceDocument(
        SourceMetadata(
            document.reference,
            title=document.file_name.rsplit(".", 1)[0],
            provider="google_drive",
            content_format="markdown",
            extra={"file_name": document.file_name},
        ),
        content,
    )


def _row(
    document: ConnectorDocument,
    *,
    status: CatalogStatus = CatalogStatus.READY,
    chunk_count: int = 3,
    revision: str | None = "1",
    error: str | None = None,
    connector_id: str | None = None,
    processing_fingerprint: str | None = PROFILE.fingerprint,
    content_fingerprint: str | None = None,
    metadata_fingerprint: str | None = None,
    provider_content_hash: str | None = None,
) -> CatalogDocument:
    return CatalogDocument(
        reference=document.reference,
        file_name=document.file_name,
        title=document.file_name.rsplit(".", 1)[0],
        content_format="markdown",
        status=status,
        created_at=NOW,
        updated_at=NOW,
        chunk_count=chunk_count,
        error=error,
        revision=revision,
        connector_id=connector_id
        if connector_id is not None
        else document.extra.get("connector_id"),
        content_fingerprint=content_fingerprint,
        metadata_fingerprint=metadata_fingerprint,
        processing_fingerprint=processing_fingerprint,
        provider_content_hash=provider_content_hash,
    )


class RecordingConnector:
    """KnowledgeConnector double that lists prepared documents and fetches sources."""

    def __init__(
        self,
        documents: Sequence[ConnectorDocument],
        sources: dict[str, SourceDocument] | None = None,
        *,
        fetch_errors: dict[str, BaseException] | None = None,
        list_error: BaseException | None = None,
    ) -> None:
        self.documents = tuple(documents)
        self.sources = sources or {}
        self.fetch_errors = fetch_errors or {}
        self.list_error = list_error
        self.fetched: list[ConnectorDocument] = []

    def list_documents(self) -> Sequence[ConnectorDocument]:
        if self.list_error is not None:
            raise self.list_error
        return self.documents

    def fetch_document(self, document: ConnectorDocument) -> SourceDocument:
        self.fetched.append(document)
        error = self.fetch_errors.get(document.source_id)
        if error is not None:
            raise error
        return self.sources[document.source_id]


class RecordingIngest:
    """Records ingest requests and returns a fixed chunk count or error."""

    publishes_vectors = False

    def __init__(
        self,
        *,
        chunk_count: int = 2,
        chunks_embedded: int | None = None,
        chunks_reused: int = 0,
        error: BaseException | None = None,
    ) -> None:
        self.chunk_count = chunk_count
        self.chunks_embedded = (
            chunk_count if chunks_embedded is None else chunks_embedded
        )
        self.chunks_reused = chunks_reused
        self.error = error
        self.calls: list[IngestRequest] = []

    def execute(self, request: IngestRequest) -> IngestResponse:
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        return IngestResponse(
            accepted_ids=[document.source_id for document in request.documents],
            chunk_count=self.chunk_count,
            chunks_embedded=self.chunks_embedded,
            chunks_reused=self.chunks_reused,
        )


class CountingFailCatalog(InMemoryDocumentCatalog):
    """Fails on a chosen upsert call number (1-based, including setup writes)."""

    def __init__(self, *, fail_on_call: int) -> None:
        super().__init__()
        self.fail_on_call = fail_on_call
        self.upserts = 0

    def upsert(self, document: CatalogDocument) -> None:
        self.upserts += 1
        if self.upserts == self.fail_on_call:
            raise RuntimeError("catalog upsert failed")
        super().upsert(document)


def _use_case(
    connector: RecordingConnector,
    catalog: InMemoryDocumentCatalog,
    *,
    ingest: RecordingIngest | IngestKnowledge | None = None,
    factory: object | None = None,
    reconcile_missing: bool = False,
    reconcile_source_types: frozenset[str] = frozenset(),
    reconcile_source_id_prefixes: frozenset[str] = frozenset(),
    reconcile_connector_ids: frozenset[str] = frozenset(),
    vector_store_factory: object | None = None,
    artifact_sync: object | None = None,
) -> SyncConnectorDocuments:
    ingest = ingest or RecordingIngest()
    return SyncConnectorDocuments(
        connector=connector,
        catalog=catalog,
        ingest_factory=factory or (lambda: ingest),
        now=FixedClock(NOW),
        processing_profile=PROFILE,
        reconcile_missing=reconcile_missing,
        reconcile_source_types=reconcile_source_types,
        reconcile_source_id_prefixes=reconcile_source_id_prefixes,
        reconcile_connector_ids=reconcile_connector_ids,
        vector_store_factory=vector_store_factory,
        artifact_sync=artifact_sync,  # type: ignore[arg-type]
    )


def test_empty_folder_returns_empty_outcomes() -> None:
    connector = RecordingConnector(())
    ingest = RecordingIngest()
    response = _use_case(connector, InMemoryDocumentCatalog(), ingest=ingest).execute()
    assert response.outcomes == ()
    assert ingest.calls == []
    assert connector.fetched == []


def test_happy_path_fetches_ingests_and_persists_ready() -> None:
    listed = _listed()
    source = _source(listed)
    connector = RecordingConnector((listed,), {listed.source_id: source})
    catalog = InMemoryDocumentCatalog()
    ingest = RecordingIngest(
        chunk_count=3, chunks_embedded=1, chunks_reused=2
    )
    response = _use_case(connector, catalog, ingest=ingest).execute()

    assert len(response.outcomes) == 1
    outcome = response.outcomes[0]
    assert outcome.source_id == "file-1"
    assert outcome.status is ConnectorSyncStatus.INGESTED
    assert outcome.chunk_count == 3
    assert outcome.chunks_embedded == 1
    assert outcome.chunks_reused == 2
    assert outcome.error_type is None
    assert response.ingested_count == 1
    assert response.chunks_embedded == 1
    assert response.chunks_reused == 2
    assert connector.fetched == [listed]
    assert len(ingest.calls) == 1
    ingested = ingest.calls[0].documents[0]
    assert ingested.metadata.created_at == NOW
    assert ingested.metadata.updated_at == NOW
    assert ingested.content == source.content
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.status is CatalogStatus.READY
    assert stored.revision == "1"
    assert stored.chunk_count == 3
    assert stored.file_name == "guide.md"
    assert stored.created_at == NOW
    assert stored.updated_at == NOW


def test_ingest_pipeline_is_constructed_lazily_once() -> None:
    first = _listed("file-1")
    second = _listed("file-2", file_name="other.md")
    connector = RecordingConnector(
        (first, second),
        {first.source_id: _source(first), second.source_id: _source(second)},
    )
    ingest = RecordingIngest(chunk_count=1)
    calls = {"count": 0}

    def factory() -> RecordingIngest:
        calls["count"] += 1
        return ingest

    response = _use_case(
        connector, InMemoryDocumentCatalog(), ingest=ingest, factory=factory
    ).execute()

    assert response.ingested_count == 2
    assert calls["count"] == 1
    assert len(ingest.calls) == 2


def test_skip_only_run_does_not_construct_ingest() -> None:
    listed = _listed(revision="9")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, revision="9"))
    connector = RecordingConnector((listed,), {})
    calls = {"count": 0}

    def factory() -> RecordingIngest:
        calls["count"] += 1
        raise AssertionError("ingest must not be built for a skip-only run")

    response = _use_case(
        connector, catalog, factory=factory
    ).execute()

    assert response.skipped_count == 1
    assert calls["count"] == 0
    assert connector.fetched == []


def test_matching_ready_revision_skips_fetch_and_embed() -> None:
    listed = _listed(revision="7")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, revision="7", chunk_count=4))
    connector = RecordingConnector((listed,), {})
    ingest = RecordingIngest()
    response = _use_case(connector, catalog, ingest=ingest).execute()

    outcome = response.outcomes[0]
    assert outcome.status is ConnectorSyncStatus.SKIPPED
    assert outcome.chunk_count == 4
    assert outcome.chunks_embedded == 0
    assert outcome.chunks_reused == 0
    assert connector.fetched == []
    assert ingest.calls == []
    assert catalog.get(listed.reference) == _row(listed, revision="7", chunk_count=4)


class _RecordingArtifactSync:
    def __init__(self, *, known: frozenset[SourceReference] = frozenset()) -> None:
        self._known = set(known)
        self.ready: list[tuple[SourceDocument, str]] = []
        self.skipped: list[SourceReference] = []
        self.drains = 0
        self.metadata: list[tuple[SourceReference, str]] = []

    def has_descriptor(self, reference: SourceReference) -> bool:
        return reference in self._known

    def on_ready(self, source: SourceDocument, *, revision: str) -> None:
        self.ready.append((source, revision))
        self._known.add(source.reference)

    def on_skipped(self, reference: SourceReference) -> None:
        self.skipped.append(reference)

    def on_removed(self, reference: SourceReference) -> None:
        self._known.discard(reference)

    def on_metadata_updated(
        self, source: SourceDocument, *, revision: str
    ) -> None:
        self.metadata.append((source.reference, revision))

    def drain_pending(self) -> None:
        self.drains += 1


def test_sync_drains_reconcile_pending_after_outcomes() -> None:
    connector = RecordingConnector(())
    sync = _RecordingArtifactSync()

    _use_case(connector, InMemoryDocumentCatalog(), artifact_sync=sync).execute()

    assert sync.drains == 1


def test_skip_backfills_missing_artifact_descriptor_without_reingest() -> None:
    listed = _listed(revision="7")
    source = _source(listed)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, revision="7", chunk_count=4))
    connector = RecordingConnector((listed,), {listed.source_id: source})
    ingest = RecordingIngest()
    sync = _RecordingArtifactSync()

    response = _use_case(
        connector, catalog, ingest=ingest, artifact_sync=sync
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.SKIPPED
    assert ingest.calls == []
    assert connector.fetched == [listed]
    assert len(sync.ready) == 1
    assert sync.ready[0][1] == "7"
    assert sync.skipped == []


def test_skip_with_existing_descriptor_does_not_fetch() -> None:
    listed = _listed(revision="7")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, revision="7", chunk_count=4))
    connector = RecordingConnector((listed,), {})
    sync = _RecordingArtifactSync(known=frozenset({listed.reference}))

    response = _use_case(connector, catalog, artifact_sync=sync).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.SKIPPED
    assert connector.fetched == []
    assert sync.ready == []
    assert sync.skipped == [listed.reference]


@pytest.mark.parametrize(
    "status",
    [CatalogStatus.FAILED, CatalogStatus.DEGRADED, CatalogStatus.PENDING],
)
def test_matching_non_ready_revision_is_retried(status: CatalogStatus) -> None:
    listed = _listed(revision="3")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, status=status, revision="3", chunk_count=0))
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(chunk_count=2)
    response = _use_case(connector, catalog, ingest=ingest).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.INGESTED
    assert connector.fetched == [listed]
    assert len(ingest.calls) == 1
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.status is CatalogStatus.READY
    assert stored.revision == "3"


def test_changed_revision_replaces_old_chunks() -> None:
    listed = _listed(revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, revision="1", chunk_count=3))
    store = InMemoryVectorStore()
    ingest = IngestKnowledge(
        StubEmbeddingModel(),
        store,
        chunk_size=10,
        chunk_overlap=2,
        embedding_profile="test-profile",
    )
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    later = datetime(2026, 9, 9, 15, 0, tzinfo=UTC)
    response = SyncConnectorDocuments(
        connector=connector,
        catalog=catalog,
        ingest_factory=lambda: ingest,
        now=FixedClock(later),
        processing_profile=PROFILE,
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    assert response.updated_count == 1
    assert response.ingested_count == 0
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.revision == "2"
    assert stored.created_at == NOW
    assert stored.updated_at == later
    keys = [key for key in store.records if key[1] == "file-1"]
    assert keys
    indexes = sorted(key[2] for key in keys)
    assert indexes == list(range(len(indexes)))
    assert max(indexes) == stored.chunk_count - 1
    for record in store.records.values():
        if record.chunk.reference.source_id == "file-1":
            assert record.chunk.metadata.created_at == NOW
            assert record.chunk.metadata.updated_at == later


def test_fewer_new_chunks_leave_no_stale_higher_index_chunks() -> None:
    listed = _listed(revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, revision="1", chunk_count=3))
    store = InMemoryVectorStore()
    long_ingest = IngestKnowledge(
        StubEmbeddingModel(),
        store,
        chunk_size=10,
        chunk_overlap=2,
        embedding_profile="test-profile",
    )
    long_ingest.execute(
        IngestRequest(documents=(_source(listed, content=CONTENT),))
    )
    assert max(key[2] for key in store.records if key[1] == "file-1") > 0

    short = _source(listed, content="short")
    connector = RecordingConnector((listed,), {listed.source_id: short})
    response = SyncConnectorDocuments(
        connector=connector,
        catalog=catalog,
        ingest_factory=lambda: long_ingest,
        now=FixedClock(NOW),
        processing_profile=PROFILE,
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    keys = [key for key in store.records if key[1] == "file-1"]
    assert len(keys) == 1
    assert keys[0][2] == 0
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.chunk_count == 1
    assert stored.revision == "2"


def test_revision_change_is_not_hidden_by_unchanged_checksum_extra() -> None:
    """A rename with the same provider hash is metadata-only (issue #380)."""
    previous = _listed(file_name="old.md", revision="1", content_hash="same")
    listed = _listed(file_name="renamed.md", revision="2", content_hash="same")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, provider_content_hash="same"))
    store = InMemoryVectorStore()
    _seed_chunks(store, _source(previous), count=3)
    connector = DescribingConnector((listed,), {})
    ingest = RecordingIngest(chunk_count=1)
    response = _use_case(
        connector, catalog, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.METADATA_UPDATED
    assert response.outcomes[0].chunk_count == 3
    assert response.outcomes[0].chunks_embedded == 0
    assert response.outcomes[0].chunks_reused == 0
    assert response.chunks_embedded == 0
    assert response.chunks_reused == 0
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.revision == "2"
    assert stored.file_name == "renamed.md"
    assert connector.fetched == []
    assert ingest.calls == []


def test_documents_leaving_the_listing_are_not_deleted() -> None:
    kept = _listed("kept", file_name="kept.md", revision="1")
    left = _listed("left-scope", file_name="old.md", revision="1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(kept, revision="1"))
    catalog.upsert(_row(left, revision="1"))
    connector = RecordingConnector((kept,), {})
    ingest = RecordingIngest()
    response = _use_case(connector, catalog, ingest=ingest).execute()

    assert [outcome.source_id for outcome in response.outcomes] == ["kept"]
    assert response.outcomes[0].status is ConnectorSyncStatus.SKIPPED
    assert catalog.get(left.reference) == _row(left, revision="1")
    assert ingest.calls == []
    assert connector.fetched == []


def test_fetch_failure_preserves_ready_row_and_continues(
    caplog: pytest.LogCaptureFixture,
) -> None:
    first = _listed("file-1", revision="2")
    second = _listed("file-2", file_name="ok.md", revision="4")
    catalog = InMemoryDocumentCatalog()
    ready = _row(first, revision="1")
    catalog.upsert(ready)
    connector = RecordingConnector(
        (first, second),
        {second.source_id: _source(second)},
        fetch_errors={
            first.source_id: ConnectorError(f"could not read {SECRET}"),
        },
    )
    ingest = RecordingIngest(chunk_count=1)
    with caplog.at_level(logging.ERROR):
        response = _use_case(connector, catalog, ingest=ingest).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    assert response.outcomes[0].error_type == "ConnectorError"
    assert response.outcomes[0].chunk_count == 0
    assert SECRET not in (response.outcomes[0].error_type or "")
    assert response.outcomes[1].status is ConnectorSyncStatus.INGESTED
    assert catalog.get(first.reference) == ready
    assert catalog.get(second.reference) is not None
    assert catalog.get(second.reference).status is CatalogStatus.READY
    assert len(ingest.calls) == 1
    log_text = "\n".join(flatten_log_record(record) for record in caplog.records)
    assert SECRET not in log_text
    payloads = [
        record.getMessage()
        for record in operation_records(caplog.records, operation="connector_sync")
    ]
    assert payloads
    assert SECRET not in "".join(payloads)


def test_fetch_timeout_propagates_as_unavailable_and_aborts_sync() -> None:
    first = _listed("file-1", revision="2")
    second = _listed("file-2", file_name="ok.md")
    catalog = InMemoryDocumentCatalog()
    connector = RecordingConnector(
        (first, second),
        {first.source_id: _source(first), second.source_id: _source(second)},
        fetch_errors={first.source_id: ConnectorTimeoutError("timed out")},
    )
    ingest = RecordingIngest()

    with pytest.raises(ConnectorUnavailableError):
        _use_case(connector, catalog, ingest=ingest).execute()

    assert ingest.calls == []
    assert catalog.get(second.reference) is None
    assert len(connector.fetched) == 1


def test_fetch_failure_on_new_document_persists_failed() -> None:
    listed = _listed(revision="8")
    catalog = InMemoryDocumentCatalog()
    connector = RecordingConnector(
        (listed,),
        {},
        fetch_errors={listed.source_id: ConnectorError("could not read file")},
    )
    ingest = RecordingIngest()
    response = _use_case(connector, catalog, ingest=ingest).execute()

    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.status is CatalogStatus.FAILED
    assert stored.file_name == "guide.md"
    assert stored.revision == "8"
    assert stored.chunk_count == 0
    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    assert ingest.calls == []


def test_pre_mutation_ingest_failure_restores_previous_ready_row() -> None:
    listed = _listed(revision="2")
    catalog = InMemoryDocumentCatalog()
    previous = _row(listed, revision="1", chunk_count=5)
    catalog.upsert(previous)
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(
        error=IngestFailure("embed failed", vector_mutation_started=False)
    )
    response = _use_case(connector, catalog, ingest=ingest).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    assert response.outcomes[0].error_type == "IngestFailure"
    assert catalog.get(listed.reference) == previous


def test_pre_mutation_ingest_failure_on_new_document_persists_failed() -> None:
    listed = _listed(revision="8")
    catalog = InMemoryDocumentCatalog()
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(
        error=IngestFailure("embed failed", vector_mutation_started=False)
    )
    response = _use_case(connector, catalog, ingest=ingest).execute()

    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.status is CatalogStatus.FAILED
    assert stored.revision == "8"
    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED


def test_post_mutation_ingest_failure_persists_degraded_and_continues() -> None:
    first = _listed("file-1", revision="2")
    second = _listed("file-2", file_name="ok.md")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(first, revision="1"))
    connector = RecordingConnector(
        (first, second),
        {first.source_id: _source(first), second.source_id: _source(second)},
    )

    class _SelectiveIngest:
        def __init__(self) -> None:
            self.calls = 0

        def execute(self, request: IngestRequest) -> IngestResponse:
            self.calls += 1
            if self.calls == 1:
                raise IngestFailure("upsert failed", vector_mutation_started=True)
            return IngestResponse(
                accepted_ids=[document.source_id for document in request.documents],
                chunk_count=1,
            chunks_embedded=1,
            chunks_reused=0,
        )

    ingest = _SelectiveIngest()
    response = _use_case(connector, catalog, ingest=ingest).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    first_row = catalog.get(first.reference)
    assert first_row is not None
    assert first_row.status is CatalogStatus.DEGRADED
    assert first_row.revision == "2"
    assert response.outcomes[1].status is ConnectorSyncStatus.INGESTED
    assert catalog.get(second.reference).status is CatalogStatus.READY


def test_pending_catalog_write_failure_aborts_the_run() -> None:
    listed = _listed()
    catalog = CountingFailCatalog(fail_on_call=1)
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest()
    with pytest.raises(RuntimeError, match="catalog upsert failed"):
        _use_case(connector, catalog, ingest=ingest).execute()
    assert ingest.calls == []
    assert catalog.get(listed.reference) is None


def test_recovery_catalog_write_failure_aborts_the_run() -> None:
    listed = _listed(revision="2")
    catalog = CountingFailCatalog(fail_on_call=3)
    catalog.upsert(_row(listed, revision="1"))
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(
        error=IngestFailure("embed failed", vector_mutation_started=False)
    )
    with pytest.raises(RuntimeError, match="catalog upsert failed"):
        _use_case(connector, catalog, ingest=ingest).execute()


def test_ready_catalog_write_failure_aborts_the_run() -> None:
    listed = _listed()
    catalog = CountingFailCatalog(fail_on_call=2)
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(chunk_count=1)
    with pytest.raises(RuntimeError, match="catalog upsert failed"):
        _use_case(connector, catalog, ingest=ingest).execute()
    pending = catalog.get(listed.reference)
    assert pending is not None
    assert pending.status is CatalogStatus.PENDING


def test_ingest_factory_failure_is_run_level_not_per_document() -> None:
    listed = _listed(revision="2")
    catalog = InMemoryDocumentCatalog()
    previous = _row(listed, revision="1", chunk_count=7)
    catalog.upsert(previous)
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})

    def factory() -> RecordingIngest:
        raise RuntimeError("embedding credentials missing")

    with pytest.raises(RuntimeError, match="embedding credentials missing"):
        _use_case(connector, catalog, factory=factory).execute()
    assert catalog.get(listed.reference) == previous


def test_unknown_ingest_error_marks_degraded_and_aborts() -> None:
    listed = _listed(revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, revision="1"))
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(error=RuntimeError("store exploded"))
    with pytest.raises(RuntimeError, match="store exploded"):
        _use_case(connector, catalog, ingest=ingest).execute()
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.status is CatalogStatus.DEGRADED
    assert stored.revision == "2"
    assert stored.error == "RuntimeError"


def test_auth_failure_aborts_the_run_without_fetching_later_files() -> None:
    first = _listed("file-1")
    second = _listed("file-2", file_name="ok.md")
    connector = RecordingConnector(
        (first, second),
        {second.source_id: _source(second)},
        fetch_errors={first.source_id: ConnectorAuthError("credentials rejected")},
    )
    ingest = RecordingIngest()
    with pytest.raises(ConnectorAuthError):
        _use_case(connector, InMemoryDocumentCatalog(), ingest=ingest).execute()
    assert connector.fetched == [first]
    assert ingest.calls == []


def test_outcomes_follow_listing_order() -> None:
    first = _listed("b-file", file_name="b.md")
    second = _listed("a-file", file_name="a.md")
    connector = RecordingConnector(
        (first, second),
        {first.source_id: _source(first), second.source_id: _source(second)},
    )
    response = _use_case(connector, InMemoryDocumentCatalog()).execute()
    assert [outcome.source_id for outcome in response.outcomes] == [
        "b-file",
        "a-file",
    ]


def _github_ref(source_id: str) -> SourceReference:
    return SourceReference(source_id, SourceType.GITHUB)


def _github_listed(
    source_id: str,
    *,
    file_name: str = "guide.md",
    revision: str = "1",
    connector_id: str = "test-github",
) -> ConnectorDocument:
    extra = {"connector_id": connector_id} if connector_id else {}
    return ConnectorDocument(
        reference=_github_ref(source_id),
        file_name=file_name,
        revision=revision,
        extra=extra,
    )


class RecordingVectorStore(InMemoryVectorStore):
    """Records delete_source calls; optionally raises on a chosen call."""

    def __init__(self, *, fail_on_call: int | None = None) -> None:
        super().__init__()
        self.fail_on_call = fail_on_call
        self.delete_calls: list[SourceReference] = []

    def delete_source(self, reference: SourceReference) -> None:
        self.delete_calls.append(reference)
        if self.fail_on_call is not None and len(self.delete_calls) == self.fail_on_call:
            raise RuntimeError("vector delete failed")
        super().delete_source(reference)


def test_reconcile_deletes_missing_remote_ref_vectors_before_catalog() -> None:
    kept = _github_listed("kept", file_name="kept.md")
    gone = _github_listed("gone", file_name="gone.md")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(kept))
    catalog.upsert(_row(gone))
    store = RecordingVectorStore()
    connector = RecordingConnector((kept,), {})
    response = _use_case(
        connector,
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"test-github"}),
        vector_store_factory=lambda: store,
    ).execute()

    assert [outcome.source_id for outcome in response.outcomes] == ["kept", "gone"]
    assert response.outcomes[0].status is ConnectorSyncStatus.SKIPPED
    assert response.outcomes[1].status is ConnectorSyncStatus.REMOVED
    assert response.outcomes[1].chunk_count == 0
    assert response.removed_count == 1
    assert catalog.get(gone.reference) is None
    assert catalog.get(kept.reference) is not None
    assert store.delete_calls == [gone.reference]


def test_reconcile_off_leaves_missing_refs_untouched() -> None:
    kept = _github_listed("kept", file_name="kept.md")
    gone = _github_listed("gone", file_name="gone.md")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(kept))
    catalog.upsert(_row(gone))
    store = RecordingVectorStore()
    connector = RecordingConnector((kept,), {})
    response = _use_case(
        connector,
        catalog,
        vector_store_factory=lambda: store,
    ).execute()

    assert [outcome.source_id for outcome in response.outcomes] == ["kept"]
    assert catalog.get(gone.reference) is not None
    assert store.delete_calls == []
    assert response.removed_count == 0


def test_list_documents_raising_skips_reconcile() -> None:
    gone = _github_listed("gone", file_name="gone.md")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(gone))
    store = RecordingVectorStore()
    connector = RecordingConnector(
        (),
        list_error=ConnectorUnavailableError("rate limited"),
    )
    with pytest.raises(ConnectorUnavailableError):
        _use_case(
            connector,
            catalog,
            reconcile_missing=True,
            reconcile_source_types=frozenset({"github"}),
            reconcile_connector_ids=frozenset({"test-github"}),
            vector_store_factory=lambda: store,
        ).execute()
    assert catalog.get(gone.reference) is not None
    assert store.delete_calls == []


def test_failed_outcome_skips_same_repo_reconcile() -> None:
    listed = _github_listed("acme/docs:file-1", revision="2")
    gone = _github_listed("acme/docs:gone", file_name="gone.md")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, revision="1"))
    catalog.upsert(_row(gone))
    store = RecordingVectorStore()
    connector = RecordingConnector(
        (listed,),
        {},
        fetch_errors={listed.source_id: ConnectorError("read failed")},
    )
    response = _use_case(
        connector,
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"test-github"}),
        vector_store_factory=lambda: store,
    ).execute()

    assert response.failed_count == 1
    assert response.removed_count == 0
    assert catalog.get(gone.reference) is not None
    assert store.delete_calls == []


def test_failed_outcome_still_removes_other_repo_rows() -> None:
    listed = _github_listed("acme/docs:file-1", revision="2", connector_id="c1")
    other = _github_listed("other/repo:README.md", connector_id="c1")
    same_repo_gone = _github_listed("acme/docs:gone.md", connector_id="c1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, revision="1", connector_id="c1"))
    catalog.upsert(_row(other, connector_id="c1"))
    catalog.upsert(_row(same_repo_gone, connector_id="c1"))
    store = RecordingVectorStore()
    response = _use_case(
        RecordingConnector(
            (listed,),
            {},
            fetch_errors={listed.source_id: ConnectorError("read failed")},
        ),
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"c1"}),
        vector_store_factory=lambda: store,
    ).execute()

    assert response.failed_count == 1
    assert catalog.get(other.reference) is None
    assert catalog.get(same_repo_gone.reference) is not None
    assert response.removed_count == 1
    assert store.delete_calls == [other.reference]


def test_complete_run_listing_zero_documents_removes_every_in_scope_row() -> None:
    first = _github_listed("a-gone", file_name="a.md")
    second = _github_listed("b-gone", file_name="b.md")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(first))
    catalog.upsert(_row(second))
    store = RecordingVectorStore()
    response = _use_case(
        RecordingConnector(()),
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"test-github"}),
        vector_store_factory=lambda: store,
    ).execute()

    assert [outcome.source_id for outcome in response.outcomes] == [
        "a-gone",
        "b-gone",
    ]
    assert response.removed_count == 2
    assert catalog.all() == ()
    assert store.delete_calls == [first.reference, second.reference]


def test_reconcile_leaves_other_source_types_untouched() -> None:
    github = _github_listed("gh-1")
    drive = _listed("drive-1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(github))
    catalog.upsert(_row(drive))
    store = RecordingVectorStore()
    _use_case(
        RecordingConnector(()),
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"test-github"}),
        vector_store_factory=lambda: store,
    ).execute()

    assert catalog.get(github.reference) is None
    assert catalog.get(drive.reference) is not None
    assert store.delete_calls == [github.reference]


def test_reconcile_workspace_isolation_with_sql_catalog(tmp_path) -> None:
    from infrastructure.catalog.sql_catalog import SqlDocumentCatalog

    path = tmp_path / "catalog.sqlite"
    workspace_a = SqlDocumentCatalog(path, "ws-a")
    workspace_b = SqlDocumentCatalog(path, "ws-b")
    gone_a = _github_listed("gone-a", file_name="a.md")
    gone_b = _github_listed("gone-b", file_name="b.md")
    workspace_a.upsert(_row(gone_a))
    workspace_b.upsert(_row(gone_b))
    store = RecordingVectorStore()
    _use_case(
        RecordingConnector(()),
        workspace_a,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"test-github"}),
        vector_store_factory=lambda: store,
    ).execute()

    assert workspace_a.get(gone_a.reference) is None
    assert workspace_b.get(gone_b.reference) == _row(gone_b)
    assert store.delete_calls == [gone_a.reference]


def test_delete_source_failure_leaves_catalog_and_propagates() -> None:
    first = _github_listed("a-gone", file_name="a.md")
    second = _github_listed("b-gone", file_name="b.md")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(first))
    catalog.upsert(_row(second))
    store = RecordingVectorStore(fail_on_call=2)
    with pytest.raises(RuntimeError, match="vector delete failed"):
        _use_case(
            RecordingConnector(()),
            catalog,
            reconcile_missing=True,
            reconcile_source_types=frozenset({"github"}),
            reconcile_connector_ids=frozenset({"test-github"}),
            vector_store_factory=lambda: store,
        ).execute()
    assert catalog.get(first.reference) is None
    assert catalog.get(second.reference) is not None
    assert store.delete_calls == [first.reference, second.reference]


def test_rename_removes_old_ref_and_ingests_new() -> None:
    old = _github_listed("owner/repo:old.md", file_name="old.md")
    new = _github_listed("owner/repo:new.md", file_name="new.md", revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(old))
    store = RecordingVectorStore()
    connector = RecordingConnector((new,), {new.source_id: _source(new)})
    response = _use_case(
        connector,
        catalog,
        ingest=RecordingIngest(chunk_count=2),
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"test-github"}),
        vector_store_factory=lambda: store,
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.INGESTED
    assert response.outcomes[1].status is ConnectorSyncStatus.REMOVED
    assert response.outcomes[1].source_id == old.source_id
    assert catalog.get(old.reference) is None
    assert catalog.get(new.reference) is not None

    second = _use_case(
        RecordingConnector((new,), {}),
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"test-github"}),
        vector_store_factory=lambda: store,
    ).execute()
    assert second.outcomes[0].status is ConnectorSyncStatus.SKIPPED
    assert second.removed_count == 0


def test_re_ingest_over_ready_row_is_updated() -> None:
    listed = _github_listed("file-1", revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, revision="1"))
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    response = _use_case(connector, catalog).execute()
    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    assert response.updated_count == 1
    assert response.ingested_count == 0


def test_re_ingest_over_failed_row_is_ingested() -> None:
    listed = _github_listed("file-1", revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(
        _row(listed, status=CatalogStatus.FAILED, revision="1", chunk_count=0)
    )
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    response = _use_case(connector, catalog).execute()
    assert response.outcomes[0].status is ConnectorSyncStatus.INGESTED
    assert response.ingested_count == 1
    assert response.updated_count == 0


def test_reconcile_requires_vector_store_factory() -> None:
    with pytest.raises(ApplicationValidationError, match="vector_store_factory"):
        SyncConnectorDocuments(
            connector=RecordingConnector(()),
            catalog=InMemoryDocumentCatalog(),
            ingest_factory=lambda: RecordingIngest(),
            processing_profile=PROFILE,
            reconcile_missing=True,
            reconcile_source_types=frozenset({"github"}),
        )


def test_reconcile_requires_non_empty_source_types() -> None:
    with pytest.raises(ApplicationValidationError, match="reconcile_source_types"):
        SyncConnectorDocuments(
            connector=RecordingConnector(()),
            catalog=InMemoryDocumentCatalog(),
            ingest_factory=lambda: RecordingIngest(),
            processing_profile=PROFILE,
            reconcile_missing=True,
            vector_store_factory=lambda: RecordingVectorStore(),
        )


def test_reconcile_requires_connector_ids_or_prefixes() -> None:
    with pytest.raises(ApplicationValidationError, match="reconcile_connector_ids"):
        SyncConnectorDocuments(
            connector=RecordingConnector(()),
            catalog=InMemoryDocumentCatalog(),
            ingest_factory=lambda: RecordingIngest(),
            processing_profile=PROFILE,
            reconcile_missing=True,
            reconcile_source_types=frozenset({"github"}),
            vector_store_factory=lambda: RecordingVectorStore(),
        )


def test_reconcile_source_id_prefixes_limit_deletes() -> None:
    kept_other_repo = _github_listed("other/repo:README.md", file_name="README.md")
    gone = _github_listed("acme/docs:old.md", file_name="old.md")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(kept_other_repo))
    catalog.upsert(_row(gone))
    store = RecordingVectorStore()
    _use_case(
        RecordingConnector(()),
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_source_id_prefixes=frozenset({"acme/docs:"}),
        vector_store_factory=lambda: store,
    ).execute()
    assert catalog.get(kept_other_repo.reference) is not None
    assert catalog.get(gone.reference) is None
    assert store.delete_calls == [gone.reference]

def test_reconcile_connector_ids_isolate_other_connectors() -> None:
    kept_other = _github_listed("other/repo:README.md", connector_id="connector-b")
    gone = _github_listed("acme/docs:old.md", connector_id="connector-a")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(kept_other))
    catalog.upsert(_row(gone))
    store = RecordingVectorStore()
    _use_case(
        RecordingConnector(()),
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"connector-a"}),
        vector_store_factory=lambda: store,
    ).execute()
    assert catalog.get(kept_other.reference) is not None
    assert catalog.get(gone.reference) is None
    assert store.delete_calls == [gone.reference]


def test_reconcile_claims_legacy_null_connector_id_rows() -> None:
    """Pre-identity GitHub rows (connector_id NULL) must leave on repo change."""
    legacy = _github_listed("old/repo:SKILL.md", connector_id="")
    listed = _github_listed("new/repo:README.md", connector_id="connector-a")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(legacy, connector_id=None))
    assert catalog.get(legacy.reference) is not None
    assert catalog.get(legacy.reference).connector_id is None
    store = RecordingVectorStore()
    response = _use_case(
        RecordingConnector((listed,), {listed.source_id: _source(listed)}),
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"connector-a"}),
        vector_store_factory=lambda: store,
    ).execute()
    assert catalog.get(legacy.reference) is None
    assert response.removed_count == 1
    assert store.delete_calls == [legacy.reference]


def test_unchanged_skip_stamps_missing_connector_id() -> None:
    listed = _github_listed("acme/docs:README.md", revision="1", connector_id="connector-a")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, connector_id=None))
    response = _use_case(
        RecordingConnector((listed,), {}),
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"connector-a"}),
        vector_store_factory=lambda: RecordingVectorStore(),
    ).execute()
    assert response.outcomes[0].status is ConnectorSyncStatus.SKIPPED
    assert catalog.get(listed.reference).connector_id == "connector-a"


def test_repo_change_reconciles_stale_rows_for_same_connector() -> None:
    stale = _github_listed("old/repo:README.md", connector_id="connector-a")
    listed = _github_listed("new/repo:README.md", connector_id="connector-a")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(stale))
    store = RecordingVectorStore()
    response = _use_case(
        RecordingConnector((listed,), {listed.source_id: _source(listed)}),
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"connector-a"}),
        vector_store_factory=lambda: store,
    ).execute()
    assert catalog.get(stale.reference) is None
    assert catalog.get(listed.reference) is not None
    assert catalog.get(listed.reference).connector_id == "connector-a"
    assert response.removed_count == 1


def test_failed_listing_outcome_skips_reconcile() -> None:
    stale = _github_listed("acme/docs:old.md")
    listed = _github_listed("acme/docs:new.md")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(stale))
    store = RecordingVectorStore()

    class PartialConnector(RecordingConnector):
        def fetch_document(self, document: ConnectorDocument):
            from domain.errors import ConnectorError

            raise ConnectorError("unavailable")

    response = _use_case(
        PartialConnector((listed,)),
        catalog,
        reconcile_missing=True,
        reconcile_source_types=frozenset({"github"}),
        reconcile_connector_ids=frozenset({"test-github"}),
        vector_store_factory=lambda: store,
    ).execute()
    assert response.failed_count == 1
    assert response.removed_count == 0
    assert catalog.get(stale.reference) is not None
    assert store.delete_calls == []



# --------------------------------------------------------------------------
# Fingerprint decision table (#380)
# --------------------------------------------------------------------------


class DescribingConnector(RecordingConnector):
    """Connector that can rebuild metadata from the listing without fetching."""

    def __init__(
        self,
        documents: Sequence[ConnectorDocument],
        sources: dict[str, SourceDocument] | None = None,
        *,
        describe_error: BaseException | None = None,
    ) -> None:
        super().__init__(documents, sources)
        self.describe_error = describe_error
        self.described: list[tuple[ConnectorDocument, SourceMetadata]] = []

    def describe_document(
        self, document: ConnectorDocument, previous: SourceMetadata
    ) -> SourceMetadata:
        self.described.append((document, previous))
        if self.describe_error is not None:
            raise self.describe_error
        return SourceMetadata(
            document.reference,
            title=document.file_name.rsplit(".", 1)[0],
            provider="google_drive",
            content_format=previous.content_format,
            extra={"file_name": document.file_name},
        )


class CountingVectorStore(InMemoryVectorStore):
    """Records metadata updates; can fail them or report a fixed count."""

    def __init__(
        self,
        *,
        update_error: BaseException | None = None,
        reported_count: int | None = None,
    ) -> None:
        super().__init__()
        self.update_error = update_error
        self.reported_count = reported_count
        self.updates: list[tuple[SourceReference, SourceMetadata]] = []

    def update_source_metadata(
        self, reference: SourceReference, metadata: SourceMetadata
    ) -> int:
        self.updates.append((reference, metadata))
        if self.update_error is not None:
            raise self.update_error
        count = super().update_source_metadata(reference, metadata)
        return count if self.reported_count is None else self.reported_count


class FailingLexicalIndex(InMemoryLexicalIndex):
    def __init__(self) -> None:
        super().__init__()
        self.fail_updates = True

    def update_source_metadata(
        self, reference: SourceReference, metadata: SourceMetadata
    ) -> int:
        if self.fail_updates:
            raise RuntimeError("bm25 rebuild failed")
        return super().update_source_metadata(reference, metadata)


def _fingerprinted_row(
    document: ConnectorDocument,
    *,
    content: str = CONTENT,
    chunk_count: int = 3,
    provider_content_hash: str | None = None,
    processing_fingerprint: str | None = PROFILE.fingerprint,
) -> CatalogDocument:
    """A READY row written by a fingerprinting sync for ``_source(document)``."""
    return _row(
        document,
        revision=document.revision,
        chunk_count=chunk_count,
        processing_fingerprint=processing_fingerprint,
        content_fingerprint=fingerprint_text(content),
        metadata_fingerprint=fingerprint_metadata(_source(document).metadata),
        provider_content_hash=provider_content_hash,
    )


def _seed_chunks(
    store: InMemoryVectorStore, source: SourceDocument, *, count: int
) -> None:
    metadata = dataclasses.replace(source.metadata, created_at=NOW, updated_at=NOW)
    store.upsert(
        [
            EmbeddedChunk(
                DocumentChunk(metadata, index, f"chunk {index}"), [1.0, 0.0]
            )
            for index in range(count)
        ]
    )


def _chunk_metadata(
    store: InMemoryVectorStore, reference: SourceReference
) -> list[SourceMetadata]:
    return [chunk.metadata for chunk in store.list_source_chunks(reference).chunks]


def test_provider_hash_rename_updates_metadata_without_fetch_or_embed() -> None:
    previous = _listed(file_name="spec.md", revision="41", content_hash="9f1")
    listed = _listed(
        file_name="Cancellation spec.md", revision="42", content_hash="9f1"
    )
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, chunk_count=6, provider_content_hash="9f1"))
    store = CountingVectorStore()
    _seed_chunks(store, _source(previous), count=6)
    connector = DescribingConnector((listed,), {})
    ingest = RecordingIngest()

    response = _use_case(
        connector, catalog, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.METADATA_UPDATED
    assert response.outcomes[0].chunk_count == 6
    assert response.metadata_updated_count == 1
    assert connector.fetched == []
    assert ingest.calls == []
    expected = SourceMetadata(
        listed.reference,
        title="Cancellation spec",
        provider="google_drive",
        content_format="markdown",
        extra={"file_name": "Cancellation spec.md"},
        created_at=NOW,
        updated_at=NOW,
    )
    assert _chunk_metadata(store, listed.reference) == [expected] * 6
    assert [chunk.content for chunk in store.list_source_chunks(listed.reference).chunks] == [
        f"chunk {index}" for index in range(6)
    ]
    stored = catalog.get(listed.reference)
    assert stored == CatalogDocument(
        reference=listed.reference,
        file_name="Cancellation spec.md",
        title="Cancellation spec",
        content_format="markdown",
        status=CatalogStatus.READY,
        created_at=NOW,
        updated_at=NOW,
        chunk_count=6,
        error=None,
        revision="42",
        content_fingerprint=fingerprint_text(CONTENT),
        metadata_fingerprint=fingerprint_metadata(expected),
        processing_fingerprint=PROFILE.fingerprint,
        provider_content_hash="9f1",
    )


def test_equal_text_with_changed_metadata_rewrites_vectors_once_fetched() -> None:
    previous = _listed(file_name="old.md", revision="1")
    listed = _listed(file_name="renamed.md", revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, chunk_count=2))
    store = CountingVectorStore()
    _seed_chunks(store, _source(previous), count=2)
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest()

    response = _use_case(
        connector, catalog, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.METADATA_UPDATED
    assert connector.fetched == [listed]
    assert ingest.calls == []
    assert len(store.updates) == 1
    assert {metadata.title for metadata in _chunk_metadata(store, listed.reference)} == {
        "renamed"
    }
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.revision == "2"
    assert stored.file_name == "renamed.md"
    assert stored.title == "renamed"
    assert stored.metadata_fingerprint == fingerprint_metadata(_source(listed).metadata)
    assert stored.content_fingerprint == fingerprint_text(CONTENT)


def test_equal_text_and_metadata_advances_catalog_without_vector_writes() -> None:
    previous = _listed(revision="1")
    listed = _listed(revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, chunk_count=2))
    store = CountingVectorStore()
    _seed_chunks(store, _source(previous), count=2)
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest()

    response = _use_case(
        connector, catalog, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.METADATA_UPDATED
    assert response.outcomes[0].chunk_count == 2
    assert store.updates == []
    assert ingest.calls == []
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.revision == "2"


def test_equal_text_with_changed_content_format_reingests() -> None:
    previous = _listed(file_name="notes.txt", revision="1")
    listed = _listed(file_name="notes.md", revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(
        dataclasses.replace(
            _fingerprinted_row(previous, chunk_count=2), content_format="txt"
        )
    )
    store = CountingVectorStore()
    _seed_chunks(store, _source(previous), count=2)
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(chunk_count=3)

    response = _use_case(
        connector, catalog, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    assert len(ingest.calls) == 1
    assert store.updates == []
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.content_format == "markdown"
    assert stored.chunk_count == 3


def test_changed_text_reingests_and_stores_new_fingerprints() -> None:
    previous = _listed(revision="1")
    listed = _listed(revision="2", content_hash="new-hash")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, provider_content_hash="old-hash"))
    edited = _source(listed, content="edited body")
    connector = DescribingConnector((listed,), {listed.source_id: edited})
    ingest = RecordingIngest(chunk_count=4)
    store = CountingVectorStore()

    response = _use_case(
        connector, catalog, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    assert connector.described == []
    assert connector.fetched == [listed]
    assert len(ingest.calls) == 1
    assert store.updates == []
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.status is CatalogStatus.READY
    assert stored.chunk_count == 4
    assert stored.content_fingerprint == fingerprint_text("edited body")
    assert stored.metadata_fingerprint == fingerprint_metadata(edited.metadata)
    assert stored.processing_fingerprint == PROFILE.fingerprint
    assert stored.provider_content_hash == "new-hash"


def test_new_document_ready_row_carries_fingerprints() -> None:
    listed = _listed(content_hash="9f1")
    source = _source(listed)
    connector = RecordingConnector((listed,), {listed.source_id: source})
    catalog = InMemoryDocumentCatalog()

    _use_case(connector, catalog).execute()

    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.content_fingerprint == fingerprint_text(CONTENT)
    assert stored.metadata_fingerprint == fingerprint_metadata(source.metadata)
    assert stored.processing_fingerprint == PROFILE.fingerprint
    assert stored.provider_content_hash == "9f1"


def test_processing_profile_change_reingests_unchanged_revision() -> None:
    listed = _listed(revision="7", content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(
        _fingerprinted_row(
            listed, provider_content_hash="9f1", processing_fingerprint=OTHER_PROFILE_FP
        )
    )
    connector = DescribingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(chunk_count=5)

    response = _use_case(connector, catalog, ingest=ingest).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    assert connector.fetched == [listed]
    assert len(ingest.calls) == 1
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.processing_fingerprint == PROFILE.fingerprint
    assert stored.chunk_count == 5


def test_profile_change_with_failed_reingest_keeps_old_profile() -> None:
    listed = _listed(revision="7")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(listed, processing_fingerprint=OTHER_PROFILE_FP))
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(
        error=IngestFailure("dimension mismatch", vector_mutation_started=True)
    )

    response = _use_case(connector, catalog, ingest=ingest).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.status is CatalogStatus.DEGRADED
    assert stored.processing_fingerprint == OTHER_PROFILE_FP
    assert stored.content_fingerprint == fingerprint_text(CONTENT)


def test_legacy_row_with_same_revision_adopts_profile_without_fetch(
    caplog: pytest.LogCaptureFixture,
) -> None:
    listed = _listed(revision="7")
    legacy = _row(listed, revision="7", chunk_count=4, processing_fingerprint=None)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(legacy)
    connector = RecordingConnector((listed,), {})
    ingest = RecordingIngest()

    with caplog.at_level(logging.INFO):
        response = _use_case(connector, catalog, ingest=ingest).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.SKIPPED
    assert response.outcomes[0].chunk_count == 4
    assert connector.fetched == []
    assert ingest.calls == []
    assert catalog.get(listed.reference) == _row(
        listed, revision="7", chunk_count=4, processing_fingerprint=PROFILE.fingerprint
    )
    outcomes = [
        record.getMessage()
        for record in operation_records(caplog.records, operation="connector_sync")
    ]
    assert any('"outcome":"processing_profile_adopted"' in line for line in outcomes)


def test_legacy_row_with_changed_revision_is_fetched_and_reingested() -> None:
    previous = _listed(revision="1")
    listed = _listed(revision="2", content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(previous, revision="1", processing_fingerprint=None))
    connector = DescribingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(chunk_count=2)

    response = _use_case(connector, catalog, ingest=ingest).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    assert connector.described == []
    assert connector.fetched == [listed]
    assert len(ingest.calls) == 1
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.processing_fingerprint == PROFILE.fingerprint
    assert stored.content_fingerprint == fingerprint_text(CONTENT)
    assert stored.provider_content_hash == "9f1"


def test_legacy_row_whose_reingest_fails_keeps_unknown_profile() -> None:
    previous = _listed(revision="1")
    listed = _listed(revision="2")
    legacy = _row(previous, revision="1", processing_fingerprint=None)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(legacy)
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(
        error=IngestFailure("embed failed", vector_mutation_started=False)
    )

    response = _use_case(connector, catalog, ingest=ingest).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    assert catalog.get(listed.reference) == legacy


@pytest.mark.parametrize(
    ("stored_hash", "listed_hash"),
    [(None, "9f1"), ("9f1", None), (None, None), ("9f1", "other")],
)
def test_provider_hash_shortcut_needs_both_hashes_equal(
    stored_hash: str | None, listed_hash: str | None
) -> None:
    previous = _listed(revision="1")
    listed = _listed(revision="2", content_hash=listed_hash)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, provider_content_hash=stored_hash))
    store = CountingVectorStore()
    _seed_chunks(store, _source(previous), count=3)
    connector = DescribingConnector((listed,), {listed.source_id: _source(listed)})

    response = _use_case(
        connector, catalog, vector_store_factory=lambda: store
    ).execute()

    assert connector.described == []
    assert connector.fetched == [listed]
    assert response.outcomes[0].status is ConnectorSyncStatus.METADATA_UPDATED


def test_provider_hash_shortcut_needs_a_describing_connector() -> None:
    previous = _listed(revision="1", content_hash="9f1")
    listed = _listed(revision="2", content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, provider_content_hash="9f1"))
    store = CountingVectorStore()
    _seed_chunks(store, _source(previous), count=3)
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})

    response = _use_case(
        connector, catalog, vector_store_factory=lambda: store
    ).execute()

    assert connector.fetched == [listed]
    assert response.outcomes[0].status is ConnectorSyncStatus.METADATA_UPDATED


def test_describe_failure_falls_back_to_fetch() -> None:
    previous = _listed(file_name="old.md", revision="1", content_hash="9f1")
    listed = _listed(file_name="new.md", revision="2", content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, provider_content_hash="9f1"))
    store = CountingVectorStore()
    _seed_chunks(store, _source(previous), count=3)
    connector = DescribingConnector(
        (listed,),
        {listed.source_id: _source(listed)},
        describe_error=ConnectorError("previous metadata unusable"),
    )

    response = _use_case(
        connector, catalog, vector_store_factory=lambda: store
    ).execute()

    assert len(connector.described) == 1
    assert connector.fetched == [listed]
    assert response.outcomes[0].status is ConnectorSyncStatus.METADATA_UPDATED
    assert {metadata.title for metadata in _chunk_metadata(store, listed.reference)} == {
        "new"
    }


def test_described_content_format_change_falls_back_to_fetch_and_reingests() -> None:
    previous = _listed(file_name="notes.txt", revision="1", content_hash="9f1")
    listed = _listed(file_name="notes.md", revision="2", content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(
        dataclasses.replace(
            _fingerprinted_row(previous, provider_content_hash="9f1"),
            content_format="txt",
        )
    )
    store = CountingVectorStore()
    _seed_chunks(store, _source(previous), count=3)
    connector = DescribingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(chunk_count=4)

    response = _use_case(
        connector, catalog, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert len(connector.described) == 1
    assert connector.fetched == [listed]
    assert store.updates == []
    assert len(ingest.calls) == 1
    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.content_format == "markdown"


def test_missing_previous_chunks_on_hash_path_reingests() -> None:
    previous = _listed(file_name="old.md", revision="1", content_hash="9f1")
    listed = _listed(file_name="new.md", revision="2", content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, provider_content_hash="9f1"))
    store = CountingVectorStore()
    connector = DescribingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(chunk_count=2)

    response = _use_case(
        connector, catalog, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    assert response.metadata_updated_count == 0
    assert connector.described == []
    assert store.updates == []
    assert connector.fetched == [listed]
    assert len(ingest.calls) == 1
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.chunk_count == 2


@pytest.mark.parametrize("reported_count", [0, 2])
def test_inconsistent_update_count_on_hash_path_reingests(reported_count: int) -> None:
    previous = _listed(file_name="old.md", revision="1", content_hash="9f1")
    listed = _listed(file_name="new.md", revision="2", content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, provider_content_hash="9f1"))
    store = CountingVectorStore(reported_count=reported_count)
    _seed_chunks(store, _source(previous), count=3)
    connector = DescribingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(chunk_count=3)

    response = _use_case(
        connector, catalog, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    assert connector.fetched == [listed]
    assert len(ingest.calls) == 1


@pytest.mark.parametrize("reported_count", [0, 1])
def test_inconsistent_update_count_on_text_path_reuses_fetched_source(
    reported_count: int,
) -> None:
    previous = _listed(file_name="old.md", revision="1")
    listed = _listed(file_name="new.md", revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, chunk_count=3))
    store = CountingVectorStore(reported_count=reported_count)
    _seed_chunks(store, _source(previous), count=3)
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(chunk_count=3)
    pending_seen: list[CatalogDocument] = []

    class SpyCatalog(InMemoryDocumentCatalog):
        def upsert(self, document: CatalogDocument) -> None:
            pending_seen.append(document)
            super().upsert(document)

    spy = SpyCatalog()
    spy.upsert(catalog.get(previous.reference))  # type: ignore[arg-type]
    pending_seen.clear()

    response = _use_case(
        connector, spy, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    assert response.metadata_updated_count == 0
    assert connector.fetched == [listed]
    assert len(ingest.calls) == 1
    assert ingest.calls[0].documents[0].content == CONTENT
    assert [row.status for row in pending_seen] == [
        CatalogStatus.PENDING,
        CatalogStatus.READY,
    ]


def test_vector_store_failure_on_metadata_path_leaves_catalog_unchanged() -> None:
    previous = _listed(file_name="old.md", revision="1", content_hash="9f1")
    listed = _listed(file_name="new.md", revision="2", content_hash="9f1")
    row = _fingerprinted_row(previous, provider_content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(row)
    store = CountingVectorStore(update_error=VectorStoreError("chroma down"))
    _seed_chunks(store, _source(previous), count=3)
    connector = DescribingConnector((listed,), {})
    ingest = RecordingIngest()

    response = _use_case(
        connector, catalog, ingest=ingest, vector_store_factory=lambda: store
    ).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    assert response.outcomes[0].error_type == "VectorStoreError"
    assert catalog.get(listed.reference) == row
    assert ingest.calls == []


def test_unknown_error_on_metadata_path_propagates_without_catalog_write() -> None:
    previous = _listed(file_name="old.md", revision="1", content_hash="9f1")
    listed = _listed(file_name="new.md", revision="2", content_hash="9f1")
    row = _fingerprinted_row(previous, provider_content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(row)
    store = CountingVectorStore(update_error=RuntimeError("unexpected"))
    _seed_chunks(store, _source(previous), count=3)

    with pytest.raises(RuntimeError, match="unexpected"):
        _use_case(
            DescribingConnector((listed,), {}),
            catalog,
            vector_store_factory=lambda: store,
        ).execute()

    assert catalog.get(listed.reference) == row


def test_lexical_failure_fails_closed_and_next_sync_converges() -> None:
    previous = _listed(file_name="old.md", revision="1", content_hash="9f1")
    listed = _listed(file_name="new.md", revision="2", content_hash="9f1")
    row = _fingerprinted_row(previous, provider_content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(row)
    vector = InMemoryVectorStore()
    lexical = FailingLexicalIndex()
    store = DualWriteVectorStore(vector, lexical)
    _seed_chunks(vector, _source(previous), count=3)
    _seed_chunks(lexical, _source(previous), count=3)  # type: ignore[arg-type]
    connector = DescribingConnector((listed,), {})

    first = _use_case(connector, catalog, vector_store_factory=lambda: store).execute()

    assert first.outcomes[0].status is ConnectorSyncStatus.FAILED
    assert first.outcomes[0].error_type == "VectorStoreError"
    assert catalog.get(listed.reference) == row
    assert {metadata.title for metadata in _chunk_metadata(vector, listed.reference)} == {
        "new"
    }

    lexical.fail_updates = False
    second = _use_case(connector, catalog, vector_store_factory=lambda: store).execute()

    assert second.outcomes[0].status is ConnectorSyncStatus.METADATA_UPDATED
    assert {item.chunk.metadata.title for item in lexical.records.values()} == {"new"}
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.revision == "2"
    assert connector.fetched == []


def test_catalog_failure_after_vector_update_aborts_the_run() -> None:
    previous = _listed(file_name="old.md", revision="1", content_hash="9f1")
    listed = _listed(file_name="new.md", revision="2", content_hash="9f1")
    catalog = CountingFailCatalog(fail_on_call=2)
    catalog.upsert(_fingerprinted_row(previous, provider_content_hash="9f1"))
    store = CountingVectorStore()
    _seed_chunks(store, _source(previous), count=3)

    with pytest.raises(RuntimeError, match="catalog upsert failed"):
        _use_case(
            DescribingConnector((listed,), {}),
            catalog,
            vector_store_factory=lambda: store,
        ).execute()

    assert len(store.updates) == 1
    stored = catalog.get(listed.reference)
    assert stored is not None
    assert stored.revision == "1"


def test_metadata_change_without_vector_store_factory_reingests() -> None:
    previous = _listed(file_name="old.md", revision="1")
    listed = _listed(file_name="new.md", revision="2")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous))
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    ingest = RecordingIngest(chunk_count=3)

    response = _use_case(connector, catalog, ingest=ingest).execute()

    assert response.outcomes[0].status is ConnectorSyncStatus.UPDATED
    assert connector.fetched == [listed]
    assert len(ingest.calls) == 1


def test_metadata_updated_counts_separately_from_other_statuses() -> None:
    previous = _listed(revision="1", content_hash="9f1")
    listed = _listed(revision="2", content_hash="9f1")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_fingerprinted_row(previous, provider_content_hash="9f1"))
    store = CountingVectorStore()
    _seed_chunks(store, _source(previous), count=3)

    response = _use_case(
        DescribingConnector((listed,), {}),
        catalog,
        vector_store_factory=lambda: store,
    ).execute()

    assert response.metadata_updated_count == 1
    assert response.updated_count == 0
    assert response.skipped_count == 0
    assert response.ingested_count == 0


# --- Stable source identity (#383) ---

CONN = "conn-drive-1"
SCOPE = "gdrive:root:folder1"
FIRST_SEEN = datetime(2026, 1, 1, tzinfo=UTC)


def _listed_identity(
    source_id: str = "file-1",
    *,
    file_name: str = "guide.md",
    revision: str = "1",
    external_id: str | None = "gdrive:file:file-1",
    scope: str = SCOPE,
    locator: str | None = None,
    content_hash: str | None = None,
) -> ConnectorDocument:
    return ConnectorDocument(
        reference=_reference(source_id),
        file_name=file_name,
        revision=revision,
        content_hash=content_hash,
        external_id=external_id,
        scope=scope,
        locator=locator or file_name,
        extra={"connector_id": CONN},
    )


def _identity_row(
    source_id: str,
    *,
    external_id: str | None = "gdrive:file:file-1",
    locator: str = "guide.md",
    state: str = "active",
    removed_at: datetime | None = None,
) -> SourceIdentity:
    return SourceIdentity(
        reference=_reference(source_id),
        connector_id=CONN,
        scope=SCOPE,
        external_id=external_id,
        locator=locator,
        state=state,  # type: ignore[arg-type]
        first_seen_at=FIRST_SEEN,
        last_seen_at=FIRST_SEEN,
        removed_at=removed_at,
    )


def _identity_use_case(
    connector: RecordingConnector,
    catalog: InMemoryDocumentCatalog,
    identities: InMemorySourceIdentityStore,
    *,
    ingest: RecordingIngest | None = None,
    reconcile_missing: bool = False,
    fully_listed_scopes: frozenset[str] = frozenset({SCOPE}),
    vector_store_factory: object | None = None,
) -> SyncConnectorDocuments:
    ingest = ingest or RecordingIngest()
    kwargs: dict[str, object] = {}
    if reconcile_missing:
        kwargs["reconcile_missing"] = True
        kwargs["reconcile_source_types"] = frozenset({SourceType.GOOGLE_DRIVE})
        kwargs["vector_store_factory"] = vector_store_factory or (
            lambda: InMemoryVectorStore()
        )
    return SyncConnectorDocuments(
        connector=connector,
        catalog=catalog,
        ingest_factory=lambda: ingest,
        now=FixedClock(NOW),
        processing_profile=PROFILE,
        identity_store=identities,
        connector_id=CONN,
        fully_listed_scopes=fully_listed_scopes,
        **kwargs,  # type: ignore[arg-type]
    )


def test_identity_config_requires_all_or_none() -> None:
    connector = RecordingConnector(())
    catalog = InMemoryDocumentCatalog()
    with pytest.raises(ApplicationValidationError, match="identity_store"):
        SyncConnectorDocuments(
            connector=connector,
            catalog=catalog,
            ingest_factory=lambda: RecordingIngest(),
            now=FixedClock(NOW),
            processing_profile=PROFILE,
            identity_store=InMemorySourceIdentityStore(),
            connector_id=CONN,
        )


def test_lazy_upgrade_binds_identity_and_skips_without_reembed() -> None:
    listed = _listed_identity()
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, connector_id=CONN))
    identities = InMemorySourceIdentityStore()
    ingest = RecordingIngest()
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    response = _identity_use_case(
        connector, catalog, identities, ingest=ingest
    ).execute()
    assert response.outcomes[0].status is ConnectorSyncStatus.SKIPPED
    assert ingest.calls == []
    assert connector.fetched == []
    bound = identities.for_connection(CONN)
    assert len(bound) == 1
    assert bound[0].reference == listed.reference
    assert bound[0].external_id == "gdrive:file:file-1"


def test_catalog_without_identity_converges_to_same_logical_reference() -> None:
    listed = _listed_identity()
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(listed, connector_id=CONN))
    identities = InMemorySourceIdentityStore()
    connector = RecordingConnector((listed,), {listed.source_id: _source(listed)})
    first = _identity_use_case(connector, catalog, identities).execute()
    second = _identity_use_case(connector, catalog, identities).execute()
    assert first.outcomes[0].source_id == "file-1"
    assert second.outcomes[0].source_id == "file-1"
    assert second.outcomes[0].status is ConnectorSyncStatus.SKIPPED
    assert len(identities.for_connection(CONN)) == 1


def test_external_id_keeps_logical_reference_across_proposed_id_change() -> None:
    identities = InMemorySourceIdentityStore()
    identities.upsert(
        _identity_row("logical-1", locator="old-name.md", external_id="gdrive:file:abc")
    )
    catalog = InMemoryDocumentCatalog()
    old = _listed_identity("logical-1", file_name="old-name.md", external_id="gdrive:file:abc")
    catalog.upsert(_row(old, connector_id=CONN))
    listed = _listed_identity(
        "proposed-new",
        file_name="new-name.md",
        external_id="gdrive:file:abc",
        locator="new-name.md",
        revision="2",
    )
    source = _source(dataclasses.replace(listed, reference=_reference("logical-1")))
    connector = RecordingConnector((listed,), {"logical-1": source})
    ingest = RecordingIngest(chunk_count=2)
    response = _identity_use_case(
        connector, catalog, identities, ingest=ingest
    ).execute()
    outcome = response.outcomes[0]
    assert outcome.source_id == "logical-1"
    assert outcome.previous_locator == "old-name.md"
    assert outcome.status is ConnectorSyncStatus.UPDATED
    assert catalog.get(_reference("proposed-new")) is None
    assert catalog.get(_reference("logical-1")) is not None
    assert identities.for_connection(CONN)[0].locator == "new-name.md"


def test_restored_overrides_status_after_successful_sync() -> None:
    identities = InMemorySourceIdentityStore()
    identities.upsert(
        _identity_row(
            "file-1",
            state="removed",
            removed_at=FIRST_SEEN,
        )
    )
    catalog = InMemoryDocumentCatalog()
    listed = _listed_identity()
    source = _source(listed)
    connector = RecordingConnector((listed,), {listed.source_id: source})
    response = _identity_use_case(connector, catalog, identities).execute()
    outcome = response.outcomes[0]
    assert outcome.status is ConnectorSyncStatus.RESTORED
    assert response.restored_count == 1
    assert outcome.chunks_embedded == outcome.chunk_count
    assert outcome.chunks_reused == 0
    assert response.chunks_embedded == outcome.chunks_embedded
    bound = identities.for_connection(CONN)[0]
    assert bound.state == "active"
    assert bound.removed_at is None


def test_failed_sync_leaves_removed_tombstone() -> None:
    identities = InMemorySourceIdentityStore()
    identities.upsert(
        _identity_row("file-1", state="removed", removed_at=FIRST_SEEN)
    )
    catalog = InMemoryDocumentCatalog()
    listed = _listed_identity()
    connector = RecordingConnector(
        (listed,),
        fetch_errors={"file-1": ConnectorError("gone")},
    )
    response = _identity_use_case(connector, catalog, identities).execute()
    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    bound = identities.for_connection(CONN)[0]
    assert bound.state == "removed"
    assert bound.removed_at == FIRST_SEEN


def test_reconcile_tombstones_missing_identity_in_fully_listed_scope() -> None:
    identities = InMemorySourceIdentityStore()
    identities.upsert(_identity_row("gone", external_id="gdrive:file:gone"))
    catalog = InMemoryDocumentCatalog()
    gone = _listed_identity("gone", external_id="gdrive:file:gone")
    catalog.upsert(_row(gone, connector_id=CONN))
    connector = RecordingConnector(())
    response = _identity_use_case(
        connector,
        catalog,
        identities,
        reconcile_missing=True,
        vector_store_factory=lambda: InMemoryVectorStore(),
    ).execute()
    assert response.removed_count == 1
    assert response.outcomes[0].status is ConnectorSyncStatus.REMOVED
    assert catalog.get(_reference("gone")) is None
    bound = identities.for_connection(CONN)[0]
    assert bound.state == "removed"
    assert bound.removed_at is not None


def test_reconcile_skips_other_connector_identities() -> None:
    identities = InMemorySourceIdentityStore()
    identities.upsert(_identity_row("mine", external_id="gdrive:file:mine"))
    other = SourceIdentity(
        reference=_reference("theirs"),
        connector_id="other-conn",
        scope=SCOPE,
        external_id="gdrive:file:theirs",
        locator="theirs.md",
        state="active",
        first_seen_at=FIRST_SEEN,
        last_seen_at=FIRST_SEEN,
        removed_at=None,
    )
    identities.upsert(other)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(_listed_identity("mine", external_id="gdrive:file:mine"), connector_id=CONN))
    catalog.upsert(
        _row(
            _listed_identity("theirs", external_id="gdrive:file:theirs"),
            connector_id="other-conn",
        )
    )
    connector = RecordingConnector(())
    response = _identity_use_case(
        connector,
        catalog,
        identities,
        reconcile_missing=True,
        vector_store_factory=lambda: InMemoryVectorStore(),
    ).execute()
    assert response.removed_count == 1
    assert response.outcomes[0].source_id == "mine"
    assert identities._records[_reference("theirs")].state == "active"


def test_reconcile_does_not_delete_same_scope_when_failures() -> None:
    identities = InMemorySourceIdentityStore()
    identities.upsert(_identity_row("ok", external_id="gdrive:file:ok", locator="ok.md"))
    identities.upsert(
        _identity_row("gone", external_id="gdrive:file:gone", locator="gone.md")
    )
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(
        _row(
            _listed_identity("ok", external_id="gdrive:file:ok", file_name="ok.md"),
            connector_id=CONN,
            revision="1",
        )
    )
    catalog.upsert(
        _row(
            _listed_identity("gone", external_id="gdrive:file:gone", file_name="gone.md"),
            connector_id=CONN,
        )
    )
    listed = _listed_identity(
        "ok",
        external_id="gdrive:file:ok",
        file_name="ok.md",
        revision="2",
    )
    connector = RecordingConnector(
        (listed,),
        fetch_errors={"ok": ConnectorError("boom")},
    )
    response = _identity_use_case(
        connector,
        catalog,
        identities,
        reconcile_missing=True,
        vector_store_factory=lambda: InMemoryVectorStore(),
    ).execute()
    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    assert response.removed_count == 0
    assert catalog.get(_reference("gone")) is not None
    assert identities._records[_reference("gone")].state == "active"


def test_reconcile_tombstones_identities_outside_fully_listed_scopes() -> None:
    identities = InMemorySourceIdentityStore()
    fa = SourceIdentity(
        reference=_reference("fa"),
        connector_id=CONN,
        scope="gdrive:root:A",
        external_id="gdrive:file:fa",
        locator="fa.md",
        state="active",
        first_seen_at=FIRST_SEEN,
        last_seen_at=FIRST_SEEN,
        removed_at=None,
    )
    fb = SourceIdentity(
        reference=_reference("fb"),
        connector_id=CONN,
        scope="gdrive:root:B",
        external_id="gdrive:file:fb",
        locator="fb.md",
        state="active",
        first_seen_at=FIRST_SEEN,
        last_seen_at=FIRST_SEEN,
        removed_at=None,
    )
    identities.upsert(fa)
    identities.upsert(fb)
    catalog = InMemoryDocumentCatalog()
    listed_fa = dataclasses.replace(
        _listed_identity("fa", external_id="gdrive:file:fa", file_name="fa.md"),
        scope="gdrive:root:A",
    )
    listed_fb = dataclasses.replace(
        _listed_identity("fb", external_id="gdrive:file:fb", file_name="fb.md"),
        scope="gdrive:root:B",
    )
    catalog.upsert(_row(listed_fa, connector_id=CONN))
    catalog.upsert(_row(listed_fb, connector_id=CONN))
    connector = RecordingConnector((listed_fb,), {"fb": _source(listed_fb)})
    response = _identity_use_case(
        connector,
        catalog,
        identities,
        reconcile_missing=True,
        fully_listed_scopes=frozenset({"gdrive:root:B"}),
        vector_store_factory=lambda: InMemoryVectorStore(),
    ).execute()
    assert response.removed_count == 1
    assert catalog.get(_reference("fa")) is None
    assert catalog.get(_reference("fb")) is not None
    assert identities._records[_reference("fa")].state == "removed"
    assert identities._records[_reference("fb")].state == "active"


def test_jira_cross_project_move_remints_source_id() -> None:
    old_ref = SourceReference("site/ENG:ENG-1", SourceType.JIRA)
    new_ref = SourceReference("site/OPS:OPS-5", SourceType.JIRA)
    external_id = "jira:site:issue:100"
    identities = InMemorySourceIdentityStore()
    identities.upsert(
        SourceIdentity(
            reference=old_ref,
            connector_id=CONN,
            scope="jira:site:project:ENG",
            external_id=external_id,
            locator="ENG-1",
            state="active",
            first_seen_at=FIRST_SEEN,
            last_seen_at=FIRST_SEEN,
            removed_at=None,
        )
    )
    old_doc = ConnectorDocument(
        reference=old_ref,
        file_name="ENG-1.md",
        revision="1",
        external_id=external_id,
        scope="jira:site:project:ENG",
        locator="ENG-1",
        extra={"connector_id": CONN},
    )
    listed = ConnectorDocument(
        reference=new_ref,
        file_name="OPS-5.md",
        revision="2",
        external_id=external_id,
        scope="jira:site:project:OPS",
        locator="OPS-5",
        extra={"connector_id": CONN},
    )
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(old_doc, connector_id=CONN))
    source = SourceDocument(
        SourceMetadata(
            new_ref,
            title="OPS-5",
            provider="jira",
            content_format="markdown",
            extra={"connector_id": CONN},
        ),
        "moved issue body",
    )
    connector = RecordingConnector((listed,), {"site/OPS:OPS-5": source})
    ingest = RecordingIngest(chunk_count=2)
    response = SyncConnectorDocuments(
        connector=connector,
        catalog=catalog,
        ingest_factory=lambda: ingest,
        now=FixedClock(NOW),
        processing_profile=PROFILE,
        identity_store=identities,
        connector_id=CONN,
        fully_listed_scopes=frozenset({"jira:site:project:OPS"}),
        reconcile_missing=True,
        reconcile_source_types=frozenset({SourceType.JIRA}),
        vector_store_factory=lambda: InMemoryVectorStore(),
    ).execute()
    assert response.outcomes[0].source_id == "site/OPS:OPS-5"
    assert catalog.get(old_ref) is None
    assert catalog.get(new_ref) is not None
    active = [
        row
        for row in identities.for_connection(CONN)
        if row.state == "active"
    ]
    assert len(active) == 1
    assert active[0].reference == new_ref
    assert active[0].external_id == external_id
    assert active[0].scope == "jira:site:project:OPS"
    assert active[0].first_seen_at == FIRST_SEEN
    retired = identities._records[old_ref]
    assert retired.state == "removed"
    assert retired.external_id is None


def test_jira_remint_failure_keeps_old_content_and_external_id() -> None:
    old_ref = SourceReference("site/ENG:ENG-1", SourceType.JIRA)
    new_ref = SourceReference("site/OPS:OPS-5", SourceType.JIRA)
    external_id = "jira:site:issue:100"
    identities = InMemorySourceIdentityStore()
    identities.upsert(
        SourceIdentity(
            reference=old_ref,
            connector_id=CONN,
            scope="jira:site:project:ENG",
            external_id=external_id,
            locator="ENG-1",
            state="active",
            first_seen_at=FIRST_SEEN,
            last_seen_at=FIRST_SEEN,
            removed_at=None,
        )
    )
    old_doc = ConnectorDocument(
        reference=old_ref,
        file_name="ENG-1.md",
        revision="1",
        external_id=external_id,
        scope="jira:site:project:ENG",
        locator="ENG-1",
        extra={"connector_id": CONN},
    )
    listed = ConnectorDocument(
        reference=new_ref,
        file_name="OPS-5.md",
        revision="2",
        external_id=external_id,
        scope="jira:site:project:OPS",
        locator="OPS-5",
        extra={"connector_id": CONN},
    )
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(old_doc, connector_id=CONN))
    connector = RecordingConnector(
        (listed,),
        fetch_errors={"site/OPS:OPS-5": ConnectorError("transient")},
    )
    response = SyncConnectorDocuments(
        connector=connector,
        catalog=catalog,
        ingest_factory=lambda: RecordingIngest(),
        now=FixedClock(NOW),
        processing_profile=PROFILE,
        identity_store=identities,
        connector_id=CONN,
        fully_listed_scopes=frozenset({"jira:site:project:OPS"}),
        reconcile_missing=True,
        reconcile_source_types=frozenset({SourceType.JIRA}),
        vector_store_factory=lambda: InMemoryVectorStore(),
    ).execute()
    assert response.outcomes[0].status is ConnectorSyncStatus.FAILED
    assert catalog.get(old_ref) is not None
    assert catalog.get(old_ref).status is CatalogStatus.READY
    bound = identities._records[old_ref]
    assert bound.state == "active"
    assert bound.external_id == external_id
    assert bound.first_seen_at == FIRST_SEEN
    assert response.removed_count == 0


def test_jira_remint_failure_keeps_old_row_when_both_projects_selected() -> None:
    old_ref = SourceReference("site/ENG:ENG-1", SourceType.JIRA)
    new_ref = SourceReference("site/OPS:OPS-5", SourceType.JIRA)
    external_id = "jira:site:issue:100"
    identities = InMemorySourceIdentityStore()
    identities.upsert(
        SourceIdentity(
            reference=old_ref,
            connector_id=CONN,
            scope="jira:site:project:ENG",
            external_id=external_id,
            locator="ENG-1",
            state="active",
            first_seen_at=FIRST_SEEN,
            last_seen_at=FIRST_SEEN,
            removed_at=None,
        )
    )
    old_doc = ConnectorDocument(
        reference=old_ref,
        file_name="ENG-1.md",
        revision="1",
        external_id=external_id,
        scope="jira:site:project:ENG",
        locator="ENG-1",
        extra={"connector_id": CONN},
    )
    listed = ConnectorDocument(
        reference=new_ref,
        file_name="OPS-5.md",
        revision="2",
        external_id=external_id,
        scope="jira:site:project:OPS",
        locator="OPS-5",
        extra={"connector_id": CONN},
    )
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_row(old_doc, connector_id=CONN))
    connector = RecordingConnector(
        (listed,),
        fetch_errors={"site/OPS:OPS-5": ConnectorError("transient")},
    )
    response = SyncConnectorDocuments(
        connector=connector,
        catalog=catalog,
        ingest_factory=lambda: RecordingIngest(),
        now=FixedClock(NOW),
        processing_profile=PROFILE,
        identity_store=identities,
        connector_id=CONN,
        fully_listed_scopes=frozenset(
            {"jira:site:project:ENG", "jira:site:project:OPS"}
        ),
        reconcile_missing=True,
        reconcile_source_types=frozenset({SourceType.JIRA}),
        vector_store_factory=lambda: InMemoryVectorStore(),
    ).execute()
    assert [outcome.status for outcome in response.outcomes] == [
        ConnectorSyncStatus.FAILED
    ]
    assert response.removed_count == 0
    assert catalog.get(old_ref) is not None
    assert catalog.get(old_ref).status is CatalogStatus.READY
    bound = identities._records[old_ref]
    assert bound.state == "active"
    assert bound.external_id == external_id
    assert bound.first_seen_at == FIRST_SEEN


def test_reconcile_deselected_scope_without_row_does_not_count_removed() -> None:
    identities = InMemorySourceIdentityStore()
    fa = SourceIdentity(
        reference=_reference("fa"),
        connector_id=CONN,
        scope="gdrive:root:A",
        external_id="gdrive:file:fa",
        locator="fa.md",
        state="active",
        first_seen_at=FIRST_SEEN,
        last_seen_at=FIRST_SEEN,
        removed_at=None,
    )
    fb = SourceIdentity(
        reference=_reference("fb"),
        connector_id=CONN,
        scope="gdrive:root:B",
        external_id="gdrive:file:fb",
        locator="fb.md",
        state="active",
        first_seen_at=FIRST_SEEN,
        last_seen_at=FIRST_SEEN,
        removed_at=None,
    )
    identities.upsert(fa)
    identities.upsert(fb)
    catalog = InMemoryDocumentCatalog()
    listed_fb = dataclasses.replace(
        _listed_identity("fb", external_id="gdrive:file:fb", file_name="fb.md"),
        scope="gdrive:root:B",
    )
    # Selection already purged fa; only fb remains in the catalog.
    catalog.upsert(_row(listed_fb, connector_id=CONN))
    connector = RecordingConnector((listed_fb,), {"fb": _source(listed_fb)})
    response = _identity_use_case(
        connector,
        catalog,
        identities,
        reconcile_missing=True,
        fully_listed_scopes=frozenset({"gdrive:root:B"}),
        vector_store_factory=lambda: InMemoryVectorStore(),
    ).execute()
    assert response.removed_count == 0
    assert identities._records[_reference("fa")].state == "removed"
    assert identities._records[_reference("fb")].state == "active"
    assert catalog.get(_reference("fb")) is not None
