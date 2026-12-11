"""SyncConnectorDocuments stage/count reporting inside one tracked sync (ADR 0019 §4, §5, §9)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import pytest

from application.contracts import ConnectorSyncStatus
from application.ingest_knowledge import IngestKnowledge
from application.progress.reporting import clear_active_operation
from application.sync_connector import SyncConnectorDocuments
from composition.progress.vocabulary import CONNECTOR_SYNC
from domain.errors import ConnectorNotFoundError
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ConnectorDocument,
    ProcessingProfile,
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from domain.progress import OperationCounts, OperationStatus
from test.application.progress.recording import (
    OP,
    OWNER,
    RecordingProgressStore,
    default_lifecycle,
    dedupe,
)
from test.document_doubles import FixedClock, InMemoryDocumentCatalog
from test.doubles import InMemoryVectorStore, StubEmbeddingModel
from test.infrastructure.progress.store_contract import FakeClock

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
CONTENT = "abcdefghijklmnopqrstuvwxyz"
PROFILE = ProcessingProfile(
    chunker_version="1", chunk_size=10, chunk_overlap=2, embedding_model="test-embedding"
)


@pytest.fixture(autouse=True)
def _clean_context() -> None:
    clear_active_operation()
    yield
    clear_active_operation()


def _listed(source_id: str, revision: str = "1") -> ConnectorDocument:
    return ConnectorDocument(
        reference=SourceReference(source_id, SourceType.GITHUB),
        file_name=f"{source_id}.md",
        revision=revision,
        extra={"connector_id": "conn-1"},
    )


def _source(document: ConnectorDocument, content: str = CONTENT) -> SourceDocument:
    return SourceDocument(
        SourceMetadata(
            document.reference,
            title=document.file_name,
            provider="github",
            content_format="markdown",
            extra={"file_name": document.file_name, "connector_id": "conn-1"},
        ),
        content,
    )


class _Connector:
    def __init__(
        self,
        documents: Sequence[ConnectorDocument],
        *,
        content: str = CONTENT,
        fail: frozenset[str] = frozenset(),
        on_fetch=None,
    ) -> None:
        self.documents = tuple(documents)
        self.content = content
        self.fail = fail
        self.on_fetch = on_fetch

    def list_documents(self) -> Sequence[ConnectorDocument]:
        return self.documents

    def fetch_document(self, document: ConnectorDocument) -> SourceDocument:
        if self.on_fetch is not None:
            self.on_fetch()
        if document.source_id in self.fail:
            raise ConnectorNotFoundError("document vanished")
        return _source(document, self.content)


def _sync(
    connector: _Connector,
    catalog: InMemoryDocumentCatalog,
    vectors: InMemoryVectorStore,
    *,
    reconcile: bool = False,
) -> SyncConnectorDocuments:
    ingest = IngestKnowledge(
        StubEmbeddingModel(),
        vectors,
        chunk_size=10,
        chunk_overlap=2,
        embedding_profile="test-profile",
    )
    return SyncConnectorDocuments(
        connector=connector,
        catalog=catalog,
        ingest_factory=lambda: ingest,
        now=FixedClock(NOW),
        processing_profile=PROFILE,
        reconcile_missing=reconcile,
        reconcile_source_types=frozenset({SourceType.GITHUB}) if reconcile else frozenset(),
        reconcile_connector_ids=frozenset({"conn-1"}) if reconcile else frozenset(),
        vector_store_factory=(lambda: vectors) if reconcile else None,
    )


def _ready_row(document: ConnectorDocument) -> CatalogDocument:
    return CatalogDocument(
        reference=document.reference,
        file_name=document.file_name,
        title=document.file_name,
        content_format="markdown",
        status=CatalogStatus.READY,
        created_at=NOW,
        updated_at=NOW,
        chunk_count=3,
        error=None,
        revision=document.revision,
        connector_id="conn-1",
        processing_fingerprint=PROFILE.fingerprint,
    )


def test_sync_reports_listing_documents_nested_ingest_and_finalizing() -> None:
    skipped = _listed("skip")
    fresh = _listed("fresh")
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_ready_row(skipped))
    progress = RecordingProgressStore()
    with default_lifecycle(progress).track(OWNER, kind=CONNECTOR_SYNC, operation_id=OP, subject="github"):
        response = _sync(_Connector((skipped, fresh)), catalog, InMemoryVectorStore()).execute()
    assert [o.status for o in response.outcomes] == [
        ConnectorSyncStatus.SKIPPED,
        ConnectorSyncStatus.INGESTED,
    ]
    assert dedupe(progress.stages) == [
        "listing",
        "syncing_document",
        "chunking",
        "embedding",
        "indexing",
        "syncing_document",
        "finalizing",
    ]
    counts = [counts for _, counts in progress.updates if counts is not None]
    assert counts[0] == OperationCounts(0, None)
    assert OperationCounts(0, 2) in counts and OperationCounts(1, 2) in counts
    assert counts[-1] == OperationCounts(2, 2)
    snapshot = progress.snapshot()
    assert snapshot is not None and snapshot.status is OperationStatus.SUCCEEDED


def test_cached_content_skips_embedding_stage() -> None:
    first = _listed("doc", revision="1")
    catalog = InMemoryDocumentCatalog()
    vectors = InMemoryVectorStore()
    _sync(_Connector((first,)), catalog, vectors).execute()
    progress = RecordingProgressStore()
    renamed = _listed("doc-renamed", revision="2")
    with default_lifecycle(progress).track(OWNER, kind=CONNECTOR_SYNC, operation_id=OP):
        _sync(_Connector((renamed,)), catalog, vectors).execute()
    assert "chunking" in progress.stages
    assert "embedding" not in progress.stages


def test_partial_document_failure_still_succeeds_progress() -> None:
    progress = RecordingProgressStore()
    with default_lifecycle(progress).track(OWNER, kind=CONNECTOR_SYNC, operation_id=OP):
        response = _sync(
            _Connector((_listed("ok"), _listed("bad")), fail=frozenset({"bad"})),
            InMemoryDocumentCatalog(),
            InMemoryVectorStore(),
        ).execute()
    assert ConnectorSyncStatus.FAILED in {o.status for o in response.outcomes}
    snapshot = progress.snapshot()
    assert snapshot is not None
    assert snapshot.status is OperationStatus.SUCCEEDED
    assert snapshot.counts == OperationCounts(2, 2)


def test_reconcile_reports_reconciling_stage() -> None:
    progress = RecordingProgressStore()
    with default_lifecycle(progress).track(OWNER, kind=CONNECTOR_SYNC, operation_id=OP):
        _sync(
            _Connector((_listed("only"),)),
            InMemoryDocumentCatalog(),
            InMemoryVectorStore(),
            reconcile=True,
        ).execute()
    assert dedupe(progress.stages)[-2:] == ["reconciling", "finalizing"]


def test_token_refresh_reentry_resets_counts_with_monotonic_sequence() -> None:
    progress = RecordingProgressStore()
    sequences: list[int] = []
    original_update = progress.update

    def spy(*args, **kwargs):  # type: ignore[no-untyped-def]
        accepted = original_update(*args, **kwargs)
        snapshot = progress.snapshot()
        if snapshot is not None:
            sequences.append(snapshot.sequence)
        return accepted

    progress.update = spy  # type: ignore[method-assign]
    with default_lifecycle(progress).track(OWNER, kind=CONNECTOR_SYNC, operation_id=OP):
        catalog = InMemoryDocumentCatalog()
        vectors = InMemoryVectorStore()
        _sync(_Connector((_listed("a"), _listed("b"), _listed("c"))), catalog, vectors).execute()
        # Composition re-runs the pipeline after refreshing a rejected token.
        _sync(_Connector((_listed("a", "2"),)), catalog, vectors).execute()
    counts = [counts for _, counts in progress.updates if counts is not None]
    second_listing = max(i for i, c in enumerate(counts) if c == OperationCounts(0, None))
    assert second_listing > 0
    assert counts[second_listing + 1] == OperationCounts(0, 1)
    assert counts[-1] == OperationCounts(1, 1)
    assert sequences == sorted(sequences) and len(set(sequences)) == len(sequences)
    snapshot = progress.snapshot()
    assert snapshot is not None and snapshot.status is OperationStatus.SUCCEEDED


def test_long_sync_heartbeats_prevent_abandonment() -> None:
    clock = FakeClock()
    stale = 7200
    progress = RecordingProgressStore(clock=clock, stale_running_seconds=stale)
    documents = tuple(_listed(f"doc-{i}") for i in range(4))
    connector = _Connector(documents, on_fetch=lambda: clock.advance(stale - 60))
    with default_lifecycle(progress).track(OWNER, kind=CONNECTOR_SYNC, operation_id=OP):
        _sync(connector, InMemoryDocumentCatalog(), InMemoryVectorStore()).execute()
        running = progress.snapshot()
        assert running is not None and running.status is OperationStatus.RUNNING
    snapshot = progress.snapshot()
    assert snapshot is not None
    assert snapshot.status is OperationStatus.SUCCEEDED
    assert snapshot.error_code is None


def test_sync_without_active_operation_is_unchanged() -> None:
    response = _sync(
        _Connector((_listed("a"),)), InMemoryDocumentCatalog(), InMemoryVectorStore()
    ).execute()
    assert [o.status for o in response.outcomes] == [ConnectorSyncStatus.INGESTED]
