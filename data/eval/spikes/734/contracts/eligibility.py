"""Eligibility rubric for core #734 cases — heuristics are not approval."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REVIEW_GATED_GAPS = frozenset({"dual_review_capacity_unavailable"})


class EligibilityBatchError(ValueError):
    """Raised when an eligibility batch violates authorization gates."""


@dataclass(frozen=True)
class EligibilityDecision:
    """Human-facing eligibility outcome for one inventory candidate."""

    source_id: str
    eligible_core: bool
    reasons: tuple[str, ...]
    blocking_gaps: tuple[str, ...]


@dataclass(frozen=True)
class StructuralEligibility:
    """Structural yield vs review-gated capacity."""

    source_id: str
    structurally_eligible: bool
    review_gated: bool
    structural_gaps: tuple[str, ...]


@dataclass(frozen=True)
class EligibilityBatchResult:
    """Aggregate eligibility batch outcome."""

    total: int
    structurally_eligible_count: int
    eligible_core_count: int
    review_gated_count: int
    kill_switch: bool
    decisions: tuple[EligibilityDecision, ...]
    structural: tuple[StructuralEligibility, ...]


def _parse_utc(value: str) -> datetime | None:
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def planning_snapshot_reconstructable(snapshot: dict[str, Any]) -> bool:
    """
    True when a verified historical content revision exists at/before cut-off.

    Timestamp alone is not sufficient.
    """
    if not isinstance(snapshot, dict):
        return False
    cutoff_raw = snapshot.get("evidence_cutoff_at")
    revision_id = snapshot.get("planning_revision_id")
    content_hash = snapshot.get("content_hash")
    revision_at_raw = snapshot.get("revision_at")
    if not cutoff_raw or not revision_id or not content_hash or not revision_at_raw:
        return False
    cutoff = _parse_utc(str(cutoff_raw))
    revision_at = _parse_utc(str(revision_at_raw))
    if cutoff is None or revision_at is None:
        return False
    return revision_at <= cutoff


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
    Apply fail-closed eligibility rules (PROTOCOL §5).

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


def structural_eligibility(decision: EligibilityDecision) -> StructuralEligibility:
    """Split review-capacity gates from structural recoverability gaps."""
    structural_gaps = tuple(
        g for g in decision.blocking_gaps if g not in REVIEW_GATED_GAPS
    )
    review_gated = any(g in REVIEW_GATED_GAPS for g in decision.blocking_gaps)
    return StructuralEligibility(
        source_id=decision.source_id,
        structurally_eligible=len(structural_gaps) == 0,
        review_gated=review_gated and len(structural_gaps) == 0,
        structural_gaps=structural_gaps,
    )


def _ticket_signals(ticket: dict[str, Any]) -> dict[str, Any]:
    reconstructable = planning_snapshot_reconstructable(ticket)
    cutoff = bool(ticket.get("evidence_cutoff_at"))
    outcome = ticket.get("outcome_evidence_exists")
    if outcome is None:
        outcome = bool(ticket.get("outcome_evidence_refs"))
    dims = ticket.get("core_dimensions_scorable_or_abstained")
    if dims is None:
        # Fail closed: scorability must be explicitly assessed.
        dims = False
    ownership = ticket.get("ownership_verified")
    return {
        "planning_snapshot_recoverable": reconstructable,
        "evidence_cutoff_explicit": cutoff,
        "outcome_evidence_exists": bool(outcome),
        "core_dimensions_scorable_or_abstained": bool(dims),
        "ownership_verified": ownership if ownership is None else bool(ownership),
    }


def run_eligibility_batch(
    *,
    tickets_path: Path,
    metadata_inspection_permitted: bool,
    dual_review_capacity: bool,
    shopnova_corpus: bool,
    floor: int = 30,
) -> EligibilityBatchResult:
    """
    Evaluate eligibility for a ticket list.

    ShopNova corpus batches require explicit metadata-inspection permission.
    """
    if shopnova_corpus and not metadata_inspection_permitted:
        raise EligibilityBatchError(
            "ShopNova metadata inspection is not permitted; "
            "refuse processing the corpus batch until the owner confirms"
        )

    payload = json.loads(Path(tickets_path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise EligibilityBatchError("tickets payload must be a list")

    decisions: list[EligibilityDecision] = []
    structural: list[StructuralEligibility] = []
    for ticket in payload:
        if not isinstance(ticket, dict):
            raise EligibilityBatchError("each ticket must be an object")
        signals = _ticket_signals(ticket)
        decision = evaluate_eligibility(
            ticket,
            dual_review_capacity=dual_review_capacity,
            **signals,
        )
        decisions.append(decision)
        structural.append(structural_eligibility(decision))

    structural_count = sum(1 for s in structural if s.structurally_eligible)
    core_count = sum(1 for d in decisions if d.eligible_core)
    review_gated_count = sum(1 for s in structural if s.review_gated)
    return EligibilityBatchResult(
        total=len(decisions),
        structurally_eligible_count=structural_count,
        eligible_core_count=core_count,
        review_gated_count=review_gated_count,
        kill_switch=structural_count < floor,
        decisions=tuple(decisions),
        structural=tuple(structural),
    )
