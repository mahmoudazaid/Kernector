"""Temporal leakage: evidence after cut-off is rejected."""

from __future__ import annotations

import pytest

from contracts.leakage import LeakageError, assert_evidence_at_or_before_cutoff


def test_evidence_at_cutoff_allowed() -> None:
    assert_evidence_at_or_before_cutoff(
        evidence_at="2026-06-01T00:00:00Z",
        cutoff_at="2026-06-01T00:00:00Z",
        evidence_id="ev-1",
    )


def test_evidence_after_cutoff_rejected() -> None:
    with pytest.raises(LeakageError, match="after cutoff"):
        assert_evidence_at_or_before_cutoff(
            evidence_at="2026-06-02T00:00:00Z",
            cutoff_at="2026-06-01T00:00:00Z",
            evidence_id="ev-future",
        )
