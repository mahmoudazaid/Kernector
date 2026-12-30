"""Case definition validation for #734 planning-time impact eval."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


REQUIRED_CASE_FIELDS = (
    "case_id",
    "source_id",
    "evidence_cutoff_at",
    "team_scope",
    "core_dimensions",
)


ALLOWED_TEAM_SCOPES = frozenset({"single_team", "cross_team", "unknown"})
CORE_DIMENSIONS = frozenset(
    {"work_items", "requirements", "tests", "conflicts"}
)
ALLOWED_IMPACT_KINDS = frozenset(
    {"work_item", "requirement", "test", "conflict", "regression_risk"}
)
KIND_TO_DIMENSION = {
    "work_item": "work_items",
    "requirement": "requirements",
    "test": "tests",
    "conflict": "conflicts",
    "regression_risk": "conflicts",
}
# Use gold_labels (not ticket ``labels``) so ordinary Jira/ShopNova label
# fields are not treated as ground-truth leakage.
FORBIDDEN_GT_KEYS = frozenset(
    {"ground_truth", "expected_impacts", "gold", "gold_labels"}
)


class CaseContractError(ValueError):
    """Raised when a case definition violates the freeze contract."""


@dataclass(frozen=True)
class ImpactCase:
    """Prediction-input case (never includes ground truth)."""

    case_id: str
    source_id: str
    evidence_cutoff_at: str
    team_scope: str
    core_dimensions: tuple[str, ...]
    raw: dict[str, Any]


def validate_case(raw: dict[str, Any]) -> ImpactCase:
    """Validate and normalize a case definition."""
    if not isinstance(raw, dict):
        raise CaseContractError("case must be an object")
    missing = [f for f in REQUIRED_CASE_FIELDS if f not in raw or raw[f] in (None, "")]
    if missing:
        raise CaseContractError(f"missing required fields: {missing}")

    team_scope = str(raw["team_scope"])
    if team_scope not in ALLOWED_TEAM_SCOPES:
        raise CaseContractError(
            f"team_scope must be one of {sorted(ALLOWED_TEAM_SCOPES)}"
        )

    dims = raw["core_dimensions"]
    if not isinstance(dims, list) or not dims:
        raise CaseContractError("core_dimensions must be a non-empty list")
    unknown = [d for d in dims if d not in CORE_DIMENSIONS]
    if unknown:
        raise CaseContractError(f"unknown core_dimensions: {unknown}")

    # Fail closed: GT keys must not appear on prediction cases.
    present = FORBIDDEN_GT_KEYS.intersection(raw)
    if present:
        raise CaseContractError(
            f"prediction case must not include GT fields: {sorted(present)}"
        )

    return ImpactCase(
        case_id=str(raw["case_id"]),
        source_id=str(raw["source_id"]),
        evidence_cutoff_at=str(raw["evidence_cutoff_at"]),
        team_scope=team_scope,
        core_dimensions=tuple(str(d) for d in dims),
        raw=raw,
    )
