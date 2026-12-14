"""Eligibility rubric for core #734 cases — heuristics are not approval."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EligibilityDecision:
    """Human-facing eligibility outcome for one inventory candidate."""

    source_id: str
    eligible_core: bool
    reasons: tuple[str, ...]
    blocking_gaps: tuple[str, ...]


def evaluate_eligibility(
    ticket: dict[str, Any],
    *,
    planning_snapshot_recoverable: bool,
    dual_review_capacity: bool,
    ownership_verified: bool | None,
    outcome_evidence_exists: bool,
    evidence_cutoff_explicit: bool,
    core_dimensions_scorable_or_abstained: bool,
) -> EligibilityDecision:
    """
    Apply fail-closed eligibility rules (PROTOCOL §4).

    Does not invent GT. Ownership defaults to unknown when unverified.
    ``dual_review_capacity`` is reviewer availability only; outcome evidence is
    a separate per-candidate input.
    """
    source_id = str(ticket.get("source_id") or ticket.get("id") or "")
    reasons: list[str] = []
    gaps: list[str] = []

    title = (ticket.get("title") or "").strip()
    if not title:
        gaps.append("missing_title")
    else:
        reasons.append("has_title")

    source_type = str(ticket.get("source_type") or "").lower()
    if source_type in {"user_story", "bug", "technical_story", "task"}:
        reasons.append(f"source_type:{source_type}")
    elif source_type == "test":
        gaps.append("source_type_test_not_primary_change")
    elif source_type == "epic":
        gaps.append("epic_too_broad_for_core_v1")
    else:
        gaps.append(f"unsupported_source_type:{source_type or 'unknown'}")

    if not planning_snapshot_recoverable:
        gaps.append("planning_snapshot_not_recoverable")
    else:
        reasons.append("planning_snapshot_recoverable")

    if not outcome_evidence_exists:
        gaps.append("outcome_evidence_missing")
    else:
        reasons.append("outcome_evidence_present")

    if not evidence_cutoff_explicit:
        gaps.append("evidence_cutoff_missing")
    else:
        reasons.append("evidence_cutoff_explicit")

    if not core_dimensions_scorable_or_abstained:
        gaps.append("core_dimensions_not_scorable_or_abstained")
    else:
        reasons.append("core_dimensions_scorable_or_abstained")

    if not dual_review_capacity:
        gaps.append("dual_review_capacity_unavailable")
    else:
        reasons.append("dual_review_capacity_ok")

    if ownership_verified is True:
        reasons.append("ownership_verified")
    else:
        reasons.append("team_scope_unknown")

    eligible = len(gaps) == 0
    return EligibilityDecision(
        source_id=source_id,
        eligible_core=eligible,
        reasons=tuple(reasons),
        blocking_gaps=tuple(gaps),
    )
