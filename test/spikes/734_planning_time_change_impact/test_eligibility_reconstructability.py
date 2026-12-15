"""Eligibility reconstructability + metadata-gated batch."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from contracts.eligibility import (
    EligibilityBatchError,
    evaluate_eligibility,
    planning_snapshot_reconstructable,
    run_eligibility_batch,
    structural_eligibility,
)


def _eligible_kwargs(**overrides):
    base = {
        "planning_snapshot_recoverable": True,
        "dual_review_capacity": True,
        "ownership_verified": None,
        "outcome_evidence_exists": True,
        "evidence_cutoff_explicit": True,
        "core_dimensions_scorable_or_abstained": True,
    }
    base.update(overrides)
    return base


def test_timestamp_only_without_revision_not_reconstructable() -> None:
    assert (
        planning_snapshot_reconstructable(
            {
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "planning_revision_id": None,
                "content_hash": None,
            }
        )
        is False
    )


def test_verified_revision_is_reconstructable() -> None:
    assert (
        planning_snapshot_reconstructable(
            {
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "planning_revision_id": "rev-1",
                "content_hash": "abc123",
                "revision_at": "2023-12-01T00:00:00Z",
            }
        )
        is True
    )


def test_future_revision_relative_to_cutoff_not_reconstructable() -> None:
    assert (
        planning_snapshot_reconstructable(
            {
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "planning_revision_id": "rev-2",
                "content_hash": "abc123",
                "revision_at": "2024-06-01T00:00:00Z",
            }
        )
        is False
    )


def test_structural_eligible_ignores_dual_review_capacity() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-1", "title": "Pay", "source_type": "user_story"},
        **_eligible_kwargs(dual_review_capacity=False),
    )
    assert decision.eligible_core is False
    assert "dual_review_capacity_unavailable" in decision.blocking_gaps
    structural = structural_eligibility(decision)
    assert structural.structurally_eligible is True
    assert structural.review_gated is True


def test_non_reconstructable_not_structurally_eligible() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-2", "title": "Pay", "source_type": "bug"},
        **_eligible_kwargs(planning_snapshot_recoverable=False),
    )
    structural = structural_eligibility(decision)
    assert structural.structurally_eligible is False
    assert "planning_snapshot_not_recoverable" in decision.blocking_gaps


def test_batch_refuses_shopnova_without_metadata_permission(
    tmp_path: Path,
) -> None:
    tickets = [
        {
            "source_id": f"SHN-{i}",
            "title": f"T{i}",
            "source_type": "user_story",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "planning_revision_id": f"rev-{i}",
            "content_hash": f"hash-{i}",
            "revision_at": "2023-01-01T00:00:00Z",
        }
        for i in range(3)
    ]
    path = tmp_path / "tickets.json"
    path.write_text(json.dumps(tickets), encoding="utf-8")
    with pytest.raises(EligibilityBatchError, match="metadata"):
        run_eligibility_batch(
            tickets_path=path,
            metadata_inspection_permitted=False,
            dual_review_capacity=False,
            shopnova_corpus=True,
        )


def test_batch_runs_synthetic_without_shopnova_flag(tmp_path: Path) -> None:
    tickets = [
        {
            "source_id": "SYN-1",
            "title": "Synthetic",
            "source_type": "user_story",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "revision_at": "2023-01-01T00:00:00Z",
            "outcome_evidence_exists": True,
            "core_dimensions_scorable_or_abstained": True,
        }
    ]
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps(tickets), encoding="utf-8")
    result = run_eligibility_batch(
        tickets_path=path,
        metadata_inspection_permitted=False,
        dual_review_capacity=False,
        shopnova_corpus=False,
        floor=1,
    )
    assert result.total == 1
    assert result.structurally_eligible_count == 1
    assert result.eligible_core_count == 0
    assert result.kill_switch is False


def test_batch_kill_switch_when_structural_yield_below_floor(
    tmp_path: Path,
) -> None:
    tickets = [
        {
            "source_id": "SYN-bad",
            "title": "Bad",
            "source_type": "epic",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "revision_at": "2023-01-01T00:00:00Z",
            "outcome_evidence_exists": True,
            "core_dimensions_scorable_or_abstained": True,
        }
    ]
    path = tmp_path / "low_yield.json"
    path.write_text(json.dumps(tickets), encoding="utf-8")
    result = run_eligibility_batch(
        tickets_path=path,
        metadata_inspection_permitted=False,
        dual_review_capacity=False,
        shopnova_corpus=False,
        floor=30,
    )
    assert result.structurally_eligible_count == 0
    assert result.kill_switch is True
