"""Producer-independent location provenance conformance suite (#698).

Valid-only checks. Malformed-input boundary tests live in
``test_accept_location_provenance`` and must not be added here.
Shared suite code is not edited per producer — new producers (#699) supply a
fixture adapter only and declare a single mode.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, Protocol

from application.contracts import IngestRequest
from application.ingest_knowledge import IngestKnowledge
from domain.citations.ports import LocationProvenance
from domain.citations.provenance import AcceptedLocationProvenance
from domain.knowledge import SourceDocument
from test.doubles import InMemoryVectorStore, StubEmbeddingModel

ProvenanceMode = Literal["segments", "line_addressable"]


class LocationProvenanceProducerFixture(Protocol):
    """Producer-independent fixture Protocol for valid provenance cases.

    Implementations declare exactly one ``mode`` and supply documents for
    that mode only. Shared suite imports only this Protocol plus domain
    ports / accept types — not producer modules.
    """

    def mode(self) -> ProvenanceMode:
        """Declared exclusive mode this producer fixture exercises."""
        ...

    def text(self) -> str:
        """Extracted text shared by the producer's valid cases."""
        ...

    def provenance(self) -> LocationProvenance | None:
        """Primary valid provenance matching :meth:`mode` (or None)."""
        ...

    def source_document(self) -> SourceDocument:
        """Document carrying :meth:`provenance` over :meth:`text`."""
        ...

    def valid_cases(self) -> Sequence[ProvenanceConformanceCase]:
        """Absent / empty / mode-specific valid cases."""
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
    mode = fixture.mode()
    assert mode in ("segments", "line_addressable"), mode

    primary = fixture.source_document()
    assert primary.content == fixture.text()
    assert primary.location_provenance is fixture.provenance()

    cases = list(fixture.valid_cases())
    assert cases, "fixture must supply at least one valid case"
    names = {case.name for case in cases}

    for required in ("absent", "empty"):
        assert required in names, f"missing required case {required!r}"

    if mode == "segments":
        assert "valid_segments" in names, "missing required case 'valid_segments'"
        assert "line_addressable" not in names, (
            "segments-mode fixture must not require line_addressable"
        )
    else:
        assert "line_addressable" in names, (
            "missing required case 'line_addressable'"
        )
        assert "valid_segments" not in names, (
            "line_addressable-mode fixture must not require valid_segments"
        )

    for case in cases:
        _assert_case_through_ingest(case, mode=mode)


def _assert_case_through_ingest(
    case: ProvenanceConformanceCase,
    *,
    mode: ProvenanceMode,
) -> None:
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
        assert mode == "line_addressable", case.name
        assert normalized.is_line_addressable is True, case.name
        assert normalized.segments == (), case.name
    else:
        assert mode == "segments", case.name
        assert normalized.is_line_addressable is False, case.name
        assert normalized.segments, case.name
