"""Approved-memory resolution labelling for structural conflicts (#675 / #331)."""

from __future__ import annotations

from application.project.resolve_conflict_labels import label_conflict_resolutions
from domain.project.conflicts import (
    DETECTION_STRUCTURAL,
    KIND_DUPLICATE_KEY,
    Conflict,
    ConflictSide,
)
from domain.project.ports import ApprovedMemoryItem, ConflictCitation


def _conflict() -> Conflict:
    return Conflict(
        kind=KIND_DUPLICATE_KEY,
        detection=DETECTION_STRUCTURAL,
        sides=(
            ConflictSide(
                source_type="jira",
                source_id="jira:A",
                revision="r1",
                locator="external_key:PROJ-1",
            ),
            ConflictSide(
                source_type="jira",
                source_id="jira:B",
                revision="r2",
                locator="external_key:PROJ-1",
            ),
        ),
    )


def test_full_cite_current_attaches_resolution() -> None:
    decision = ApprovedMemoryItem(
        item_id="dec_1",
        text="Keep both keys",
        review_state="current",
        cites=(
            ConflictCitation("jira", "jira:A", "r1"),
            ConflictCitation("jira", "jira:B", "r2"),
        ),
    )
    labelled = label_conflict_resolutions((_conflict(),), (decision,))
    assert labelled[0].resolution is not None
    assert labelled[0].resolution.decision_ids == ("dec_1",)


def test_partial_cite_does_not_resolve() -> None:
    decision = ApprovedMemoryItem(
        item_id="dec_partial",
        text="Only one side",
        review_state="current",
        cites=(ConflictCitation("jira", "jira:A", "r1"),),
    )
    labelled = label_conflict_resolutions((_conflict(),), (decision,))
    assert labelled[0].resolution is None


def test_non_current_review_state_does_not_resolve() -> None:
    decision = ApprovedMemoryItem(
        item_id="dec_stale",
        text="Needs review",
        review_state="needs_review",
        cites=(
            ConflictCitation("jira", "jira:A", "r1"),
            ConflictCitation("jira", "jira:B", "r2"),
        ),
    )
    labelled = label_conflict_resolutions((_conflict(),), (decision,))
    assert labelled[0].resolution is None


def test_multiple_matching_decisions_all_recorded_sorted() -> None:
    cites = (
        ConflictCitation("jira", "jira:A", "r1"),
        ConflictCitation("jira", "jira:B", "r2"),
    )
    decisions = (
        ApprovedMemoryItem(
            item_id="dec_b", text="B", review_state="current", cites=cites
        ),
        ApprovedMemoryItem(
            item_id="dec_a", text="A", review_state="current", cites=cites
        ),
    )
    labelled = label_conflict_resolutions((_conflict(),), decisions)
    assert labelled[0].resolution is not None
    assert labelled[0].resolution.decision_ids == ("dec_a", "dec_b")


def test_wrong_revision_cite_does_not_resolve() -> None:
    decision = ApprovedMemoryItem(
        item_id="dec_rev",
        text="Wrong revision",
        review_state="current",
        cites=(
            ConflictCitation("jira", "jira:A", "r1"),
            ConflictCitation("jira", "jira:B", "r9"),
        ),
    )
    labelled = label_conflict_resolutions((_conflict(),), (decision,))
    assert labelled[0].resolution is None
