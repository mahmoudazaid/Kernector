"""Temporal leakage: evidence after cut-off is rejected."""

from __future__ import annotations

from pathlib import Path

import pytest

from contracts.dataset import load_shopnova_v1
from contracts.leakage import (
    LeakageError,
    assert_evidence_at_or_before_cutoff,
    attach_corpus_timezone,
)

DATASET = Path(__file__).resolve().parents[3] / "data" / "eval" / "datasets" / "shopnova" / "v1"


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


def test_naive_corpus_timestamp_passes_cutoff_after_timezone_attach() -> None:
    dataset = load_shopnova_v1(DATASET)
    tz = str(dataset.meta["corpus_timezone"])
    ticket = next(
        item
        for item in dataset.corpus
        if isinstance(item.get("created_at"), str) and item["created_at"]
    )
    aware = attach_corpus_timezone(ticket["created_at"], tz)
    assert aware.endswith("Z")
    assert_evidence_at_or_before_cutoff(
        evidence_at=aware,
        cutoff_at="2027-01-01T00:00:00Z",
        evidence_id=str(ticket["source_id"]),
    )


def test_attach_corpus_timezone_rejects_missing_timezone() -> None:
    with pytest.raises(LeakageError, match="corpus_timezone"):
        attach_corpus_timezone("2026-04-21T12:31:00", "")


def test_attach_corpus_timezone_preserves_fractional_seconds() -> None:
    aware = attach_corpus_timezone("2026-06-01T00:00:00.900", "UTC")
    assert "00:00:00.900000Z" in aware
    with pytest.raises(LeakageError, match="after cutoff"):
        assert_evidence_at_or_before_cutoff(
            evidence_at=aware,
            cutoff_at="2026-06-01T00:00:00.500Z",
            evidence_id="subsecond",
        )
