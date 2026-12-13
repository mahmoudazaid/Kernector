"""Producer-independent location provenance conformance suite (#698).

Valid-only checks. Malformed-input boundary tests live in
``test_accept_location_provenance`` and must not be added here.
Shared suite code is not edited per producer — new producers (#699) supply a
fixture adapter only.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from application.contracts import IngestRequest
from application.ingest_knowledge import IngestKnowledge
from domain.citations.ports import LocationProvenance
from domain.citations.provenance import AcceptedLocationProvenance
from domain.knowledge import SourceDocument
from test.doubles import InMemoryVectorStore, StubEmbeddingModel


class LocationProvenanceProducerFixture(Protocol):
    """Producer-independent fixture Protocol for valid provenance cases.

    Implementations supply documents that carry that producer's provenance
    shapes. Shared suite imports only this Protocol plus domain ports /
    accept types — not producer modules.
    """

    def text(self) -> str:
        """Extracted text shared by the producer's valid cases."""
        ...

    def provenance(self) -> LocationProvenance | None:
        """Primary valid provenance (segments or line-addressable or None)."""
        ...

    def source_document(self) -> SourceDocument:
        """Document carrying :meth:`provenance` over :meth:`text`."""
        ...

    def valid_cases(self) -> Sequence[ProvenanceConformanceCase]:
        """Absent / empty / segments / overlaps / line-addressable cases."""
        ...


class ProvenanceConformanceCase(Protocol):
    """One valid-only ingest expectation for a producer fixture case."""

    @property
    def name(self) -> str: ...

    @property
    def document(self) -> SourceDocument: ...

    @property
    def expect_absent(self) -> bool:
        """True when ingest must normalize provenance to ``None``."""
        ...

    @property
    def expect_line_addressable(self) -> bool:
        """True when ingest must keep line-addressable accepted form."""
        ...


def assert_location_provenance_producer_conformance(
    fixture: LocationProvenanceProducerFixture,
) -> None:
    """Run valid-only conformance through real ``IngestKnowledge.execute``."""
    primary = fixture.source_document()
    assert primary.content == fixture.text()
    assert primary.location_provenance is fixture.provenance()

    cases = list(fixture.valid_cases())
    assert cases, "fixture must supply at least one valid case"
    names = {case.name for case in cases}
    for required in (
        "absent",
        "empty",
        "valid_segments",
        "overlap_same_start",
        "line_addressable",
    ):
        assert required in names, f"missing required case {required!r}"

    for case in cases:
        _assert_case_through_ingest(case)


def _assert_case_through_ingest(case: ProvenanceConformanceCase) -> None:
    store = InMemoryVectorStore()
    use_case = IngestKnowledge(
        StubEmbeddingModel(),
        store,
        chunk_size=50,
        chunk_overlap=5,
        embedding_profile="provenance-conformance",
    )
    seen: list[SourceDocument] = []
    original_chunk = use_case._chunk

    def capture(document: SourceDocument):
        seen.append(document)
        return original_chunk(document)

    use_case._chunk = capture  # type: ignore[method-assign]

    response = use_case.execute(IngestRequest(documents=[case.document]))
    assert response.accepted_ids == (case.document.source_id,)
    assert response.chunk_count >= 1
    assert len(seen) == 1
    normalized = seen[0].location_provenance

    if case.expect_absent:
        assert normalized is None, case.name
        return

    assert isinstance(normalized, AcceptedLocationProvenance), case.name
    assert not normalized.is_empty, case.name
    if case.expect_line_addressable:
        assert normalized.is_line_addressable is True, case.name
        assert normalized.segments == (), case.name
    else:
        assert normalized.is_line_addressable is False, case.name
        assert normalized.segments, case.name
