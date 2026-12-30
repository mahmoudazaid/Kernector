"""Scoring helpers for #734 — cluster bootstrap CI primary; Wilson diagnostic."""

from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Iterable

from shared.schemas.cases import CORE_DIMENSIONS, KIND_TO_DIMENSION
from shared.schemas.ground_truth import GroundTruthRecord
from shared.schemas.predictions import ImpactPrediction

MIN_CLUSTERS_FOR_GO = 2
MIN_CASES_FOR_GO = 30


@dataclass(frozen=True)
class BinaryCounts:
    """Confusion counts for one dimension."""

    true_positive: int
    false_positive: int
    false_negative: int


@dataclass(frozen=True)
class DimensionScore:
    """Point estimates and CI lower bounds."""

    precision: float | None
    recall: float | None
    precision_ci_lower: float | None
    recall_ci_lower: float | None
    counts: BinaryCounts
    ci_method: str = "wilson"


def _wilson_lower(successes: int, trials: int, z: float = 1.96) -> float | None:
    if trials <= 0:
        return None
    p = successes / trials
    z2 = z * z
    denom = 1.0 + z2 / trials
    centre = p + z2 / (2.0 * trials)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * trials)) / trials)
    return max(0.0, (centre - margin) / denom)


def score_dimension(
    counts: BinaryCounts,
    *,
    ci_method: str = "wilson",
) -> DimensionScore:
    """Compute precision/recall; Wilson lower bound is diagnostic-only by default."""
    pred_pos = counts.true_positive + counts.false_positive
    actual_pos = counts.true_positive + counts.false_negative
    precision = counts.true_positive / pred_pos if pred_pos > 0 else None
    recall = counts.true_positive / actual_pos if actual_pos > 0 else None
    return DimensionScore(
        precision=precision,
        recall=recall,
        precision_ci_lower=_wilson_lower(counts.true_positive, pred_pos),
        recall_ci_lower=_wilson_lower(counts.true_positive, actual_pos),
        counts=counts,
        ci_method=ci_method,
    )


def meets_phase1_targets(
    score: DimensionScore,
    *,
    precision_floor: float = 0.90,
    recall_floor: float = 0.80,
    require_cluster_bootstrap: bool = True,
    n_clusters: int | None = None,
    n_cases: int | None = None,
) -> bool:
    """Statistical GO uses lower CI bounds; require cluster bootstrap for GO."""
    if require_cluster_bootstrap and score.ci_method != "cluster_bootstrap":
        return False
    if require_cluster_bootstrap:
        if n_clusters is None or n_clusters < MIN_CLUSTERS_FOR_GO:
            return False
        if n_cases is None or n_cases < MIN_CASES_FOR_GO:
            return False
    if score.precision_ci_lower is None or score.recall_ci_lower is None:
        return False
    return (
        score.precision_ci_lower >= precision_floor
        and score.recall_ci_lower >= recall_floor
    )


def _impact_key(kind: str, target_id: str) -> tuple[str, str]:
    return (str(kind), str(target_id))


def score_prediction_against_gt(
    prediction: ImpactPrediction,
    gt: GroundTruthRecord,
) -> dict[str, BinaryCounts]:
    """
    Score one case.

    Abstention / unsupported with GT positives count as FN (do not shrink
    recall denominators). Pre-declared ``out_of_scope_dimensions`` stay
    unscored (0/0/0) so unrelated capabilities are not penalized.
    Dimensions where GT abstained are skipped (unscored 0/0/0).
    """
    counts: dict[str, BinaryCounts] = {
        dim: BinaryCounts(0, 0, 0) for dim in CORE_DIMENSIONS
    }

    gt_abstained = set(gt.abstained_dimensions)
    gt_by_dim: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for item in gt.impacts:
        kind = str(item["kind"])
        dim = KIND_TO_DIMENSION.get(kind)
        if dim is None or dim in gt_abstained:
            continue
        gt_by_dim[dim].add(_impact_key(kind, str(item["target_id"])))

    pred_by_dim: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for impact in prediction.impacts:
        dim = KIND_TO_DIMENSION.get(impact.kind)
        if dim is None:
            continue
        pred_by_dim[dim].add(_impact_key(impact.kind, impact.target_id))

    abstained = set(prediction.abstained_dimensions)
    unsupported = set(prediction.unsupported_dimensions)
    out_of_scope = set(prediction.out_of_scope_dimensions)

    for dim in CORE_DIMENSIONS:
        if dim in gt_abstained:
            # GT abstention: dimension is unscored for this case.
            continue

        gt_keys = gt_by_dim.get(dim, set())
        pred_keys = pred_by_dim.get(dim, set())

        if dim in out_of_scope:
            # Pre-declared out of scope: leave BinaryCounts(0, 0, 0).
            continue

        if prediction.no_impact and gt_keys:
            counts[dim] = BinaryCounts(0, 0, len(gt_keys))
            continue

        if dim in abstained or dim in unsupported:
            # GT positives become FN; no TP from abstention.
            counts[dim] = BinaryCounts(0, 0, len(gt_keys))
            continue

        tp = len(gt_keys & pred_keys)
        fp = len(pred_keys - gt_keys)
        fn = len(gt_keys - pred_keys)
        counts[dim] = BinaryCounts(tp, fp, fn)

    return counts


def aggregate_counts(
    per_case: Iterable[dict[str, BinaryCounts]],
) -> dict[str, BinaryCounts]:
    """Micro-average counts across cases."""
    totals = {dim: [0, 0, 0] for dim in CORE_DIMENSIONS}
    for case_counts in per_case:
        for dim, c in case_counts.items():
            totals[dim][0] += c.true_positive
            totals[dim][1] += c.false_positive
            totals[dim][2] += c.false_negative
    return {
        dim: BinaryCounts(v[0], v[1], v[2]) for dim, v in totals.items()
    }


def _rate(successes: int, trials: int) -> float | None:
    if trials <= 0:
        return None
    return successes / trials


@dataclass(frozen=True)
class ClusterBootstrapResult:
    """Cluster-bootstrap lower 95% CI for precision/recall."""

    precision_ci_lower: float | None
    recall_ci_lower: float | None
    precision_point: float | None
    recall_point: float | None
    n_clusters: int
    n_resamples: int
    ci_method: str = "cluster_bootstrap"


def cluster_bootstrap_ci(
    case_rows: list[dict[str, Any]],
    *,
    cluster_key: str,
    dimension: str,
    n_resamples: int = 1000,
    seed: int = 734,
    alpha: float = 0.05,
) -> ClusterBootstrapResult:
    """
    Percentile cluster bootstrap for one dimension.

    Each row: ``{cluster_key: str, counts: BinaryCounts}`` for that dimension.
    Resamples clusters with replacement; cases stay intact inside clusters.
    """
    clusters: dict[str, list[BinaryCounts]] = defaultdict(list)
    for row in case_rows:
        cid = str(row[cluster_key])
        counts = row["counts"]
        if isinstance(counts, dict):
            counts = counts[dimension]
        clusters[cid].append(counts)

    cluster_ids = sorted(clusters)
    if not cluster_ids:
        return ClusterBootstrapResult(None, None, None, None, 0, n_resamples)

    def _aggregate(selected: list[str]) -> tuple[float | None, float | None]:
        tp = fp = fn = 0
        for cid in selected:
            for c in clusters[cid]:
                tp += c.true_positive
                fp += c.false_positive
                fn += c.false_negative
        return _rate(tp, tp + fp), _rate(tp, tp + fn)

    point_p, point_r = _aggregate(cluster_ids)
    rng = random.Random(seed)
    precisions: list[float] = []
    recalls: list[float] = []
    k = len(cluster_ids)
    for _ in range(n_resamples):
        sample = [cluster_ids[rng.randrange(k)] for _ in range(k)]
        p, r = _aggregate(sample)
        if p is not None:
            precisions.append(p)
        if r is not None:
            recalls.append(r)

    def _lower(values: list[float]) -> float | None:
        if not values:
            return None
        values = sorted(values)
        idx = max(0, int(math.floor(alpha / 2.0 * len(values))) - 1)
        # Use percentile index at alpha/2
        idx = max(0, int(math.floor((alpha / 2.0) * (len(values) - 1))))
        return values[idx]

    return ClusterBootstrapResult(
        precision_ci_lower=_lower(precisions),
        recall_ci_lower=_lower(recalls),
        precision_point=point_p,
        recall_point=point_r,
        n_clusters=len(cluster_ids),
        n_resamples=n_resamples,
    )


def dimension_score_from_bootstrap(
    bootstrap: ClusterBootstrapResult,
    counts: BinaryCounts,
) -> DimensionScore:
    """Attach cluster-bootstrap lowers to a DimensionScore for GO checks."""
    point = score_dimension(counts, ci_method="cluster_bootstrap")
    return DimensionScore(
        precision=bootstrap.precision_point if bootstrap.precision_point is not None else point.precision,
        recall=bootstrap.recall_point if bootstrap.recall_point is not None else point.recall,
        precision_ci_lower=bootstrap.precision_ci_lower,
        recall_ci_lower=bootstrap.recall_ci_lower,
        counts=counts,
        ci_method="cluster_bootstrap",
    )
