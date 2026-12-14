"""Eligibility: heuristics do not auto-qualify; fail closed on gaps."""

from __future__ import annotations

from contracts.eligibility import evaluate_eligibility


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


def test_story_with_snapshot_and_reviewers_is_eligible() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-10", "title": "Add checkout", "source_type": "user_story"},
        **_eligible_kwargs(),
    )
    assert decision.eligible_core is True
    assert "team_scope_unknown" in decision.reasons


def test_test_ticket_not_eligible_as_primary_change() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-99", "title": "Unit test", "source_type": "test"},
        **_eligible_kwargs(ownership_verified=True),
    )
    assert decision.eligible_core is False
    assert "source_type_test_not_primary_change" in decision.blocking_gaps


def test_missing_planning_snapshot_blocks() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-11", "title": "Pay", "source_type": "bug"},
        **_eligible_kwargs(
            planning_snapshot_recoverable=False,
            ownership_verified=False,
        ),
    )
    assert decision.eligible_core is False
    assert "planning_snapshot_not_recoverable" in decision.blocking_gaps


def test_missing_outcome_evidence_blocks() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-12", "title": "Ship", "source_type": "user_story"},
        **_eligible_kwargs(outcome_evidence_exists=False),
    )
    assert decision.eligible_core is False
    assert "outcome_evidence_missing" in decision.blocking_gaps


def test_missing_evidence_cutoff_blocks() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-13", "title": "Ship", "source_type": "bug"},
        **_eligible_kwargs(evidence_cutoff_explicit=False),
    )
    assert decision.eligible_core is False
    assert "evidence_cutoff_missing" in decision.blocking_gaps


def test_unscorable_core_dimensions_block() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-14", "title": "Ship", "source_type": "task"},
        **_eligible_kwargs(core_dimensions_scorable_or_abstained=False),
    )
    assert decision.eligible_core is False
    assert "core_dimensions_not_scorable_or_abstained" in decision.blocking_gaps
