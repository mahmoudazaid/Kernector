"""Offline scoring + Phase 1 report builder (GT-aware; adapters must not import)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shared.schemas.cases import CORE_DIMENSIONS
from shared.schemas.ground_truth import GroundTruthRecord
from shared.schemas.predictions import ImpactPrediction
from shared.reporting.report import (
    Phase1Report,
    technical_go_status,
    validate_phase1_report,
)
from shared.scoring.scoring import (
    BinaryCounts,
    aggregate_counts,
    cluster_bootstrap_ci,
    dimension_score_from_bootstrap,
    meets_phase1_targets,
    score_dimension,
    score_prediction_against_gt,
)


class OfflineScorerError(ValueError):
    """Raised when offline scoring cannot produce a measured result."""


@dataclass(frozen=True)
class ScoredCase:
    """Per-case confusion counts keyed by dimension."""

    case_id: str
    cluster_id: str
    counts: dict[str, BinaryCounts]


@dataclass(frozen=True)
class OfflineScoreResult:
    """Aggregated scores + optional Phase 1 report draft."""

    scored_cases: tuple[ScoredCase, ...]
    totals: dict[str, BinaryCounts]
    dimension_reports: dict[str, dict[str, Any]]
    phase1_report: Phase1Report
    technical_status: str


def score_cases(
    pairs: list[tuple[ImpactPrediction, GroundTruthRecord, str]],
    *,
    cluster_key: str = "epic",
    config: str = "A",
    variant: str | None = None,
    gt_status: str = "absent",
    safety_hard_fail: bool = False,
    n_resamples: int = 500,
    seed: int = 734,
) -> OfflineScoreResult:
    """
    Score prediction/GT pairs with cluster-bootstrap CIs.

    Never claims Technical GO when GT is not frozen or safety fails.
    ``cluster_id`` is the third tuple element (value of the frozen cluster key).
    """
    scored: list[ScoredCase] = []
    for prediction, gt, cluster_id in pairs:
        if "external_toolchain_not_executed" in prediction.product_gaps:
            # Never count unexecuted external runs as measured evidence —
            # including out_of_scope stubs that would otherwise score 0/0/0
            # while still inflating n_cases / CIs.
            raise OfflineScorerError(
                f"case {prediction.case_id}: cannot score prediction with "
                "product_gaps containing external_toolchain_not_executed "
                "(not a measured run)"
            )
        counts = score_prediction_against_gt(prediction, gt)
        scored.append(
            ScoredCase(
                case_id=prediction.case_id,
                cluster_id=str(cluster_id),
                counts=counts,
            )
        )

    totals = aggregate_counts(c.counts for c in scored)
    dimension_reports: dict[str, dict[str, Any]] = {}
    precision_lowers: list[float] = []
    recall_lowers: list[float] = []

    n_cases = len(scored)
    n_clusters = len({c.cluster_id for c in scored})

    for dim in sorted(CORE_DIMENSIONS):
        contributing = [
            c
            for c in scored
            if (
                c.counts[dim].true_positive
                + c.counts[dim].false_positive
                + c.counts[dim].false_negative
            )
            > 0
        ]
        dim_n_cases = len(contributing)
        dim_n_clusters = len({c.cluster_id for c in contributing})
        rows = [
            {"cluster": c.cluster_id, "counts": c.counts[dim]} for c in scored
        ]
        boot = cluster_bootstrap_ci(
            rows,
            cluster_key="cluster",
            dimension=dim,
            n_resamples=n_resamples,
            seed=seed,
        )
        dim_score = dimension_score_from_bootstrap(boot, totals[dim])
        wilson = score_dimension(totals[dim], ci_method="wilson")
        dimension_reports[dim] = {
            "counts": {
                "tp": totals[dim].true_positive,
                "fp": totals[dim].false_positive,
                "fn": totals[dim].false_negative,
            },
            "precision": dim_score.precision,
            "recall": dim_score.recall,
            "precision_ci_lower": dim_score.precision_ci_lower,
            "recall_ci_lower": dim_score.recall_ci_lower,
            "ci_method": "cluster_bootstrap",
            "n_clusters": dim_n_clusters,
            "n_cases": dim_n_cases,
            "wilson_diagnostic": {
                "precision_ci_lower": wilson.precision_ci_lower,
                "recall_ci_lower": wilson.recall_ci_lower,
            },
            "meets_phase1_targets": meets_phase1_targets(
                dim_score,
                n_clusters=dim_n_clusters,
                n_cases=dim_n_cases,
            ),
        }
        if dim_score.precision_ci_lower is not None:
            precision_lowers.append(dim_score.precision_ci_lower)
        if dim_score.recall_ci_lower is not None:
            recall_lowers.append(dim_score.recall_ci_lower)

    # Micro across dimensions for headline report fields (exploratory until GT frozen).
    headline_p = min(precision_lowers) if precision_lowers else None
    headline_r = min(recall_lowers) if recall_lowers else None

    report_raw: dict[str, Any] = {
        "config": config,
        "gt_status": gt_status if gt_status != "absent" else "absent",
        "safety_hard_fail": safety_hard_fail,
        "ci_method": "cluster_bootstrap",
        "cluster_key": cluster_key,
        "precision_ci_lower": headline_p,
        "recall_ci_lower": headline_r,
        "outcome": None,
        "dimensions": dimension_reports,
        "n_cases": n_cases,
        "n_clusters": n_clusters,
    }
    if variant is not None:
        report_raw["variant"] = variant
    # validate_phase1_report allows absent; map if needed
    if report_raw["gt_status"] not in {
        "draft",
        "dual_reviewed",
        "frozen",
        "absent",
    }:
        report_raw["gt_status"] = "absent"

    phase1 = validate_phase1_report(report_raw)
    status = technical_go_status(phase1)
    return OfflineScoreResult(
        scored_cases=tuple(scored),
        totals=totals,
        dimension_reports=dimension_reports,
        phase1_report=phase1,
        technical_status=status,
    )


def build_phase1_report_payload(result: OfflineScoreResult) -> dict[str, Any]:
    """Serialize OfflineScoreResult into a JSON-ready Phase 1 report object."""
    payload = dict(result.phase1_report.raw)
    payload["technical_status"] = result.technical_status
    payload["n_cases"] = len(result.scored_cases)
    return payload
