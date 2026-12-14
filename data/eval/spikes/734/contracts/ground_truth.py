"""Ground-truth records for #734 — stored separately from prediction cases."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


REQUIRED_GT_FIELDS = (
    "case_id",
    "reviewer_a",
    "reviewer_b",
    "status",
    "impacts",
)

ALLOWED_GT_STATUS = frozenset({"draft", "dual_reviewed", "frozen"})
ALLOWED_IMPACT_KINDS = frozenset(
    {"work_item", "requirement", "test", "conflict", "regression_risk"}
)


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
    raw: dict[str, Any]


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
    if status in {"dual_reviewed", "frozen"} and len(impacts) == 0:
        raise GroundTruthContractError(
            "dual_reviewed/frozen GT must not invent empty impact sets without "
            "explicit abstention; provide impacts or status=draft"
        )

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
        raw=raw,
    )
