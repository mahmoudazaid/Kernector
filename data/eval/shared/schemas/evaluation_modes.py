"""Separate exploratory vs acceptance evaluation modes for #734.

Exploratory may run on ShopNova while acceptance gates remain fail-closed.
Results from the two modes must never be mixed into a single measured claim.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from shared.loaders.dataset import DRIFT_STATUS, ShopNovaDataset, require_approved_corpus


class EvaluationMode(str, Enum):
    """Authoritative evaluation mode labels."""

    EXPLORATORY = "exploratory"
    ACCEPTANCE = "acceptance"


class EvaluationModeError(ValueError):
    """Raised when mode rules or mixing guards fail."""


@dataclass(frozen=True)
class ModeGateResult:
    """Outcome of mode-specific readiness checks."""

    mode: EvaluationMode
    allowed: bool
    reasons: tuple[str, ...]
    acceptance_inconclusive: bool


def assert_modes_not_mixed(
    exploratory: dict[str, Any] | None,
    acceptance: dict[str, Any] | None,
) -> None:
    """Fail closed when a payload claims both modes as measured/acceptance-grade."""
    exp = exploratory or {}
    acc = acceptance or {}
    if exp.get("mode") == EvaluationMode.ACCEPTANCE.value:
        raise EvaluationModeError(
            "exploratory payload must not declare mode=acceptance"
        )
    if acc.get("mode") == EvaluationMode.EXPLORATORY.value and acc.get(
        "acceptance_grade"
    ):
        raise EvaluationModeError(
            "acceptance payload must not declare exploratory as acceptance_grade"
        )
    if exp.get("acceptance_grade") is True:
        raise EvaluationModeError(
            "exploratory results must never set acceptance_grade=true"
        )
    if acc.get("exploratory") is True and acc.get("acceptance_grade") is True:
        raise EvaluationModeError(
            "cannot mark the same acceptance record as both exploratory and acceptance_grade"
        )


def evaluate_acceptance_readiness(
    dataset: ShopNovaDataset,
    *,
    eligible_core: int,
    dual_review_capacity: bool,
    planning_snapshots_present: bool,
    frozen_gt_count: int,
) -> ModeGateResult:
    """Acceptance stays INCONCLUSIVE unless PROTOCOL gates are met."""
    reasons: list[str] = []
    try:
        require_approved_corpus(dataset)
    except Exception as exc:  # DatasetIntegrityError
        reasons.append(str(exc))
    if dataset.integrity_status == DRIFT_STATUS:
        reasons.append(
            "corpus_hash_drift_awaiting_reapproval — owner reapproval required "
            "before acceptance freeze (observed SHA may match pin; approved "
            "hash still differs)"
        )
    if not dual_review_capacity:
        reasons.append("dual_review_capacity unavailable")
    if not planning_snapshots_present:
        reasons.append("historical planning snapshots missing")
    if eligible_core <= 0:
        reasons.append("eligible_core=0")
    if frozen_gt_count <= 0:
        reasons.append("no frozen dual-reviewed ground truth")
    allowed = not reasons
    return ModeGateResult(
        mode=EvaluationMode.ACCEPTANCE,
        allowed=allowed,
        reasons=tuple(reasons),
        acceptance_inconclusive=not allowed,
    )


def evaluate_exploratory_readiness(
    dataset: ShopNovaDataset,
    *,
    owner_authorized_anonymized_corpus: bool = True,
) -> ModeGateResult:
    """Exploratory may proceed on ShopNova without clearing acceptance drift."""
    reasons: list[str] = []
    if not dataset.corpus:
        reasons.append("empty corpus")
    if dataset.is_private and not owner_authorized_anonymized_corpus:
        reasons.append("private corpus requires explicit owner authorization")
    if not owner_authorized_anonymized_corpus and not dataset.is_private:
        reasons.append("owner authorization for anonymized exploratory use required")
    allowed = not reasons
    notes: list[str] = []
    if dataset.integrity_status == DRIFT_STATUS:
        notes.append(
            "integrity_status remains corpus_hash_drift_awaiting_reapproval; "
            "exploratory authorized without silent acceptance reapproval"
        )
    return ModeGateResult(
        mode=EvaluationMode.EXPLORATORY,
        allowed=allowed,
        reasons=tuple(reasons + notes) if not allowed else tuple(notes),
        acceptance_inconclusive=True,
    )


def tag_result(
    *,
    mode: EvaluationMode,
    measured: bool,
    metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a mode-tagged result envelope (null metrics stay null)."""
    payload = {
        "mode": mode.value,
        "measured": measured,
        "acceptance_grade": False,
        "exploratory": mode is EvaluationMode.EXPLORATORY,
        "metrics": metrics or {},
    }
    if mode is EvaluationMode.ACCEPTANCE and measured:
        payload["acceptance_grade"] = True
        payload["exploratory"] = False
    assert_modes_not_mixed(
        payload if mode is EvaluationMode.EXPLORATORY else None,
        payload if mode is EvaluationMode.ACCEPTANCE else None,
    )
    return payload
