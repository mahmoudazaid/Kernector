"""Eligibility: heuristics do not auto-qualify; fail closed on gaps."""

from __future__ import annotations

from contracts.eligibility import evaluate_eligibility


def test_story_with_snapshot_and_reviewers_is_eligible() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-10", "title": "Add checkout", "source_type": "user_story"},
        planning_snapshot_recoverable=True,
        dual_review_capacity=True,
        ownership_verified=None,
    )
    assert decision.eligible_core is True
    assert "team_scope_unknown" in decision.reasons


def test_test_ticket_not_eligible_as_primary_change() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-99", "title": "Unit test", "source_type": "test"},
        planning_snapshot_recoverable=True,
        dual_review_capacity=True,
        ownership_verified=True,
    )
    assert decision.eligible_core is False
    assert "source_type_test_not_primary_change" in decision.blocking_gaps


def test_missing_planning_snapshot_blocks() -> None:
    decision = evaluate_eligibility(
        {"source_id": "SHN-11", "title": "Pay", "source_type": "bug"},
        planning_snapshot_recoverable=False,
        dual_review_capacity=True,
        ownership_verified=False,
    )
    assert decision.eligible_core is False
    assert "planning_snapshot_not_recoverable" in decision.blocking_gaps
