"""Hypothetical location provenance producer fixture (#698).

No real format/connector parser — exercises the producer-independent
conformance suite until #699 supplies real adapters.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from domain.citations.location import PageLocation
from domain.citations.ports import LocationProvenance
from domain.citations.provenance import (
    line_addressable_provenance,
    segments_provenance,
)
from domain.knowledge import (
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
)


@dataclass(frozen=True, slots=True)
class _Case:
    name: str
    document: SourceDocument
    expect_absent: bool
    expect_line_addressable: bool = False


class HypotheticalLocationProvenanceFixture:
    """Valid-only fixture adapter for the shared conformance suite."""

    def __init__(self) -> None:
        self._text = "abcdefghij"
        self._loc_a = PageLocation(page=1)
        self._loc_b = PageLocation(page=2)
        self._primary = segments_provenance(
            ((0, 4, self._loc_a), (4, 10, self._loc_b))
        )

    def text(self) -> str:
        return self._text

    def provenance(self) -> LocationProvenance | None:
        return self._primary

    def source_document(self) -> SourceDocument:
        return self._document(self._primary, source_id="hyp-primary")

    def valid_cases(self) -> Sequence[_Case]:
        return (
            _Case(
                name="absent",
                document=self._document(None, source_id="hyp-absent"),
                expect_absent=True,
            ),
            _Case(
                name="empty",
                document=self._document(
                    segments_provenance(()), source_id="hyp-empty"
                ),
                expect_absent=True,
            ),
            _Case(
                name="valid_segments",
                document=self._document(
                    self._primary, source_id="hyp-valid"
                ),
                expect_absent=False,
            ),
            _Case(
                name="overlap_same_start",
                document=self._document(
                    segments_provenance(
                        (
                            (0, 5, self._loc_a),
                            (0, 3, self._loc_b),
                            (2, 8, self._loc_a),
                        )
                    ),
                    source_id="hyp-overlap",
                ),
                expect_absent=False,
            ),
            _Case(
                name="line_addressable",
                document=self._document(
                    line_addressable_provenance(),
                    source_id="hyp-lines",
                ),
                expect_absent=False,
                expect_line_addressable=True,
            ),
        )

    def _document(
        self,
        provenance: object | None,
        *,
        source_id: str,
    ) -> SourceDocument:
        return SourceDocument(
            SourceMetadata(
                SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT)
            ),
            self._text,
            location_provenance=provenance,
        )
