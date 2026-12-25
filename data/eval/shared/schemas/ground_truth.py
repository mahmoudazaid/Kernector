"""Ground-truth records for #734 — stored separately from prediction cases."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shared.schemas.cases import ALLOWED_IMPACT_KINDS, CORE_DIMENSIONS


# Re-export for callers that historically imported kinds from this module.
__all__ = (
    "ALLOWED_ABSTAIN_DIMENSIONS",
    "ALLOWED_GT_STATUS",
    "ALLOWED_IMPACT_KINDS",
    "GroundTruthContractError",
    "GroundTruthRecord",
    "REQUIRED_GT_FIELDS",
    "validate_ground_truth",
)


REQUIRED_GT_FIELDS = (
    "case_id",
    "reviewer_a",
    "reviewer_b",
    "status",
    "impacts",
)

ALLOWED_GT_STATUS = frozenset({"draft", "dual_reviewed", "frozen"})
# Same vocabulary as ImpactCase.core_dimensions (PROTOCOL §6 ground truth).
ALLOWED_ABSTAIN_DIMENSIONS = CORE_DIMENSIONS


class GroundTruthContractError(ValueError):
    """Raised when a GT record violates freeze rules."""


@dataclass(frozen=True)
class GroundTruthRecord:
    """Dual-reviewed impact labels for one case."""

    case_id: str
    reviewer_a: str
    reviewer_b: str
    status: str
    impacts: tuple[dict[str, Any], ...]
    no_impact: bool
    abstained_dimensions: tuple[str, ...]
    raw: dict[str, Any]


def _explicit_empty_impact_allowed(raw: dict[str, Any]) -> bool:
    """True when reviewers explicitly recorded no impacts or abstentions."""
    if raw.get("no_impact") is True:
        return True
    abstained = raw.get("abstained_dimensions")
    return isinstance(abstained, list) and len(abstained) > 0


def validate_ground_truth(raw: dict[str, Any]) -> GroundTruthRecord:
    """Validate a GT record. Fabricated empty dual-review is rejected."""
    if not isinstance(raw, dict):
        raise GroundTruthContractError("ground truth must be an object")
    missing = [f for f in REQUIRED_GT_FIELDS if f not in raw or raw[f] in (None, "")]
    if missing:
        raise GroundTruthContractError(f"missing required fields: {missing}")

    status = str(raw["status"])
    if status not in ALLOWED_GT_STATUS:
        raise GroundTruthContractError(f"status must be one of {sorted(ALLOWED_GT_STATUS)}")

    reviewer_a = str(raw["reviewer_a"]).strip()
    reviewer_b = str(raw["reviewer_b"]).strip()
    if not reviewer_a or not reviewer_b:
        raise GroundTruthContractError("reviewer_a and reviewer_b are required")
    if status in {"dual_reviewed", "frozen"} and reviewer_a == reviewer_b:
        raise GroundTruthContractError(
            "dual_reviewed/frozen GT requires two distinct reviewers"
        )

    impacts = raw["impacts"]
    if not isinstance(impacts, list):
        raise GroundTruthContractError("impacts must be a list")

    no_impact = raw.get("no_impact") is True
    abstained_raw = raw.get("abstained_dimensions")
    if abstained_raw is None:
        abstained_dimensions: tuple[str, ...] = ()
    elif not isinstance(abstained_raw, list):
        raise GroundTruthContractError("abstained_dimensions must be a list")
    else:
        for dim in abstained_raw:
            if dim not in ALLOWED_ABSTAIN_DIMENSIONS:
                raise GroundTruthContractError(f"unknown abstained dimension: {dim!r}")
        abstained_dimensions = tuple(str(d) for d in abstained_raw)

    if status in {"dual_reviewed", "frozen"} and len(impacts) == 0:
        if not _explicit_empty_impact_allowed(raw):
            raise GroundTruthContractError(
                "dual_reviewed/frozen GT must not invent empty impact sets without "
                "explicit abstention; set no_impact=true or abstained_dimensions, "
                "or provide impacts / status=draft"
            )
        evidence_refs = raw.get("evidence_refs")
        if not isinstance(evidence_refs, list) or len(evidence_refs) == 0:
            raise GroundTruthContractError(
                "empty impacts require evidence_refs for the reviewers' no-impact "
                "or abstention conclusion"
            )

    if no_impact and len(impacts) > 0:
        raise GroundTruthContractError("no_impact=true requires an empty impacts list")

    for item in impacts:
        if not isinstance(item, dict):
            raise GroundTruthContractError("each impact must be an object")
        kind = item.get("kind")
        if kind not in ALLOWED_IMPACT_KINDS:
            raise GroundTruthContractError(f"unknown impact kind: {kind!r}")
        if not item.get("target_id"):
            raise GroundTruthContractError("impact.target_id is required")
        if not item.get("evidence_refs"):
            raise GroundTruthContractError(
                "impact.evidence_refs required for every confirmed impact"
            )

    return GroundTruthRecord(
        case_id=str(raw["case_id"]),
        reviewer_a=reviewer_a,
        reviewer_b=reviewer_b,
        status=status,
        impacts=tuple(impacts),
        no_impact=no_impact,
        abstained_dimensions=abstained_dimensions,
        raw=raw,
    )
