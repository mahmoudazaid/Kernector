"""Phase 1 report contract — never auto Technical GO without frozen GT + safety."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from contracts.freeze import ALLOWED_CI_METHODS, ALLOWED_CONFIGS


ALLOWED_GT_STATUS = frozenset({"draft", "dual_reviewed", "frozen", "absent"})
ALLOWED_OUTCOMES = frozenset(
    {"GO", "Conditional GO", "Exploratory", "Inconclusive", None}
)


class ReportContractError(ValueError):
    """Raised when a Phase 1 report violates GO gates."""


@dataclass(frozen=True)
class Phase1Report:
    """Report payload for Config A Phase 1 evaluation."""

    config: str
    gt_status: str
    safety_hard_fail: bool
    ci_method: str
    cluster_key: str
    precision_ci_lower: float | None
    recall_ci_lower: float | None
    outcome: str | None
    raw: dict[str, Any]


def validate_phase1_report(raw: dict[str, Any]) -> Phase1Report:
    """Validate report fields; reject non-bootstrap CI for GO claims."""
    if not isinstance(raw, dict):
        raise ReportContractError("report must be an object")
    required = (
        "config",
        "gt_status",
        "safety_hard_fail",
        "ci_method",
        "cluster_key",
    )
    missing = [f for f in required if f not in raw]
    if missing:
        raise ReportContractError(f"missing required report fields: {missing}")

    config = str(raw["config"])
    if config not in ALLOWED_CONFIGS:
        raise ReportContractError(f"config must be one of {sorted(ALLOWED_CONFIGS)}")

    gt_status = str(raw["gt_status"])
    if gt_status not in ALLOWED_GT_STATUS:
        raise ReportContractError(
            f"gt_status must be one of {sorted(ALLOWED_GT_STATUS)}"
        )

    ci_method = str(raw["ci_method"])
    outcome = raw.get("outcome")
    if outcome is not None:
        outcome = str(outcome)
    if outcome not in ALLOWED_OUTCOMES:
        raise ReportContractError(f"invalid outcome: {outcome!r}")

    if outcome == "GO" and ci_method not in ALLOWED_CI_METHODS:
        raise ReportContractError(
            "GO requires ci_method=cluster_bootstrap "
            f"(got {ci_method!r})"
        )
    if ci_method not in ALLOWED_CI_METHODS and outcome == "GO":
        raise ReportContractError("cluster_bootstrap required for GO")

    # Even drafting a GO outcome with wrong method is rejected above;
    # also reject validating GO-shaped reports that claim wilson-only.
    if outcome == "GO" and ci_method != "cluster_bootstrap":
        raise ReportContractError("cluster_bootstrap required for GO")

    cluster_key = str(raw["cluster_key"]).strip()
    if not cluster_key:
        raise ReportContractError("cluster_key is required")

    precision = raw.get("precision_ci_lower")
    recall = raw.get("recall_ci_lower")
    if precision is not None:
        precision = float(precision)
    if recall is not None:
        recall = float(recall)

    return Phase1Report(
        config=config,
        gt_status=gt_status,
        safety_hard_fail=bool(raw["safety_hard_fail"]),
        ci_method=ci_method,
        cluster_key=cluster_key,
        precision_ci_lower=precision,
        recall_ci_lower=recall,
        outcome=outcome,
        raw=raw,
    )


def technical_go_status(
    report: Phase1Report,
    *,
    enforce: bool = False,
    precision_floor: float = 0.90,
    recall_floor: float = 0.80,
) -> str:
    """
    Derive Technical GO eligibility.

    Never returns GO without frozen GT, cluster bootstrap CI, and clean safety.
    """
    if report.safety_hard_fail:
        if enforce:
            raise ReportContractError("safety hard-fail blocks Technical GO")
        return "blocked_safety"

    if report.gt_status != "frozen":
        return "blocked_awaiting_gt"

    if report.ci_method not in ALLOWED_CI_METHODS:
        if enforce:
            raise ReportContractError("cluster_bootstrap CI required for GO")
        return "blocked_statistics"

    if (
        report.precision_ci_lower is None
        or report.recall_ci_lower is None
        or report.precision_ci_lower < precision_floor
        or report.recall_ci_lower < recall_floor
    ):
        return "Inconclusive"

    if report.outcome == "GO":
        return "GO"
    return report.outcome or "Exploratory"
