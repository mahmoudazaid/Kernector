"""IngestKnowledge soft-reject / normalize location provenance (#698)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pytest

from application.contracts import IngestRequest
from application.ingest_knowledge import IngestKnowledge
from domain.citations.location import PageLocation
from domain.citations.provenance import (
    AcceptedLocationProvenance,
    LocationProvenanceRejectionReason,
    line_addressable_provenance,
    segments_provenance,
)
from domain.knowledge import (
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from test.doubles import InMemoryVectorStore, StubEmbeddingModel
from test.log_record import operation_payload, operation_records

CONTENT = "abcdefghijklmnopqrstuvwxyz"
CHUNK_SIZE = 10
CHUNK_OVERLAP = 2


def _document(
    source_id: str = "doc-1",
    content: str = CONTENT,
    *,
    location_provenance: object | None = None,
    source_type: str = SourceType.KNOWLEDGE_DOCUMENT,
) -> SourceDocument:
    return SourceDocument(
        SourceMetadata(SourceReference(source_id, source_type)),
        content,
        location_provenance=location_provenance,
    )


def _use_case(store: InMemoryVectorStore) -> IngestKnowledge:
    return IngestKnowledge(
        StubEmbeddingModel(),
        store,
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        embedding_profile="test-profile",
    )


def test_rejected_provenance_stripped_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = InMemoryVectorStore()
    use_case = _use_case(store)
    seen: list[SourceDocument] = []
    original_chunk = use_case._chunk

    def capture(document: SourceDocument):
        seen.append(document)
        return original_chunk(document)

    use_case._chunk = capture  # type: ignore[method-assign]

    with caplog.at_level(logging.WARNING, logger="application.ingest_knowledge"):
        response = use_case.execute(
            IngestRequest(
                documents=[_document(location_provenance=object())]
            )
        )

    assert response.accepted_ids == ("doc-1",)
    assert response.chunk_count == 3
    assert len(seen) == 1
    assert seen[0].location_provenance is None

    records = operation_records(
        caplog.records, operation="ingest_location_provenance"
    )
    assert len(records) == 1
    payload = operation_payload(records[0])
    assert payload["outcome"] == "rejected"
    assert (
        payload["reason"]
        == LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
    )
    assert payload["source_id"] == "doc-1"
    assert payload["source_type"] == SourceType.KNOWLEDGE_DOCUMENT


def test_rejected_omits_unsafe_source_fields_from_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Corrupt post-construction ids must be omitted; reason still logged."""
    from application.ingest_knowledge import _normalize_document_provenance

    document = _document(location_provenance=object())
    object.__setattr__(document.metadata.reference, "source_id", "   ")
    object.__setattr__(document.metadata.reference, "source_type", "")

    with caplog.at_level(logging.WARNING, logger="application.ingest_knowledge"):
        normalized = _normalize_document_provenance(document)

    assert normalized.location_provenance is None
    payload = operation_payload(
        operation_records(
            caplog.records, operation="ingest_location_provenance"
        )[0]
    )
    assert payload["reason"] == "unreadable_provenance"
    assert "source_id" not in payload
    assert "source_type" not in payload


def test_empty_provenance_normalized_to_absent() -> None:
    store = InMemoryVectorStore()
    use_case = _use_case(store)
    seen: list[SourceDocument] = []
    original_chunk = use_case._chunk

    def capture(document: SourceDocument):
        seen.append(document)
        return original_chunk(document)

    use_case._chunk = capture  # type: ignore[method-assign]

    use_case.execute(
        IngestRequest(
            documents=[_document(location_provenance=segments_provenance(()))]
        )
    )

    assert seen[0].location_provenance is None


def test_accepted_segments_normalized_immutable_no_producer_reentry() -> None:
    store = InMemoryVectorStore()
    use_case = _use_case(store)
    loc = PageLocation(page=1)
    calls = {"segments": 0, "line": 0}

    @dataclass(frozen=True, slots=True)
    class Counting:
        def segments(self):
            calls["segments"] += 1
            return ((0, 5, loc),)

        def is_line_addressable(self) -> bool:
            calls["line"] += 1
            return False

    raw = Counting()
    seen: list[SourceDocument] = []
    original_chunk = use_case._chunk

    def capture(document: SourceDocument):
        seen.append(document)
        return original_chunk(document)

    use_case._chunk = capture  # type: ignore[method-assign]

    use_case.execute(
        IngestRequest(documents=[_document(location_provenance=raw)])
    )

    assert isinstance(seen[0].location_provenance, AcceptedLocationProvenance)
    accepted = seen[0].location_provenance
    assert accepted.segments == ((0, 5, loc),)
    assert accepted is not raw
    # Accept reads once; later steps use Accepted form only.
    assert calls["segments"] == 1
    assert calls["line"] == 1


def test_line_addressable_accepted_on_ingest() -> None:
    store = InMemoryVectorStore()
    use_case = _use_case(store)
    seen: list[SourceDocument] = []
    original_chunk = use_case._chunk

    def capture(document: SourceDocument):
        seen.append(document)
        return original_chunk(document)

    use_case._chunk = capture  # type: ignore[method-assign]

    use_case.execute(
        IngestRequest(
            documents=[
                _document(location_provenance=line_addressable_provenance())
            ]
        )
    )

    provenance = seen[0].location_provenance
    assert isinstance(provenance, AcceptedLocationProvenance)
    assert provenance.is_line_addressable is True


def test_provenance_variants_same_ingest_counts() -> None:
    """Fingerprint / dedup matrix: provenance does not change chunk/embed counts."""
    loc = PageLocation(page=1)
    variants = [
        None,
        segments_provenance(()),
        segments_provenance(((0, 5, loc),)),
        object(),
        line_addressable_provenance(),
    ]
    results = []
    for provenance in variants:
        store = InMemoryVectorStore()
        response = _use_case(store).execute(
            IngestRequest(
                documents=[_document(location_provenance=provenance)]
            )
        )
        results.append(
            (
                response.accepted_ids,
                response.chunk_count,
                response.chunks_embedded,
                response.chunks_reused,
                len(store.records),
            )
        )

    assert len(set(results)) == 1


def test_forged_accepted_provenance_does_not_abort_batch() -> None:
    """Accepted-path defects soft-reject; sibling docs still ingest."""
    store = InMemoryVectorStore()
    forged = AcceptedLocationProvenance(segments=5)  # type: ignore[arg-type]
    response = _use_case(store).execute(
        IngestRequest(
            documents=[
                _document(source_id="good", location_provenance=None),
                _document(source_id="bad", location_provenance=forged),
            ]
        )
    )
    assert response.accepted_ids == ("good", "bad")
    assert len(store.records) > 0
