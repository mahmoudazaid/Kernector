"""Run shared provenance conformance against hypothetical fixtures (#698)."""

from __future__ import annotations

from test.domain.citations.location_provenance_conformance import (
    assert_location_provenance_producer_conformance,
)
from test.fixtures.citations.hypothetical_location_provenance import (
    HypotheticalLineAddressableProvenanceFixture,
    HypotheticalLocationProvenanceFixture,
)


def test_hypothetical_segments_producer_passes_shared_conformance() -> None:
    assert_location_provenance_producer_conformance(
        HypotheticalLocationProvenanceFixture()
    )


def test_hypothetical_line_producer_passes_shared_conformance() -> None:
    assert_location_provenance_producer_conformance(
        HypotheticalLineAddressableProvenanceFixture()
    )
