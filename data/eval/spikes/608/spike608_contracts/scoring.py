"""Path-set recall / precision / Precision@K for #608."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class PathSetCounts:
    """Confusion counts over predicted vs ground-truth paths."""

    true_positive: int
    false_positive: int
    false_negative: int


@dataclass(frozen=True)
class PathSetScore:
    """Point estimates plus Wilson 95% CI lower/upper for recall and precision."""

    precision: float | None
    recall: float | None
    precision_at_k: float | None
    precision_ci_lower: float | None
    precision_ci_upper: float | None
    recall_ci_lower: float | None
    recall_ci_upper: float | None
    counts: PathSetCounts
    k: int
    n_predicted: int
    n_ground_truth: int


def _wilson_interval(
    successes: int, trials: int, z: float = 1.96
) -> tuple[float | None, float | None]:
    if trials <= 0:
        return None, None
    p = successes / trials
    z2 = z * z
    denom = 1.0 + z2 / trials
    centre = p + z2 / (2.0 * trials)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * trials)) / trials)
    lower = max(0.0, (centre - margin) / denom)
    upper = min(1.0, (centre + margin) / denom)
    return lower, upper


def _normalize(paths: list[str] | set[str] | tuple[str, ...]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in paths:
        path = str(raw).strip().replace("\\", "/")
        if not path or path in seen:
            continue
        seen.add(path)
        ordered.append(path)
    return ordered


def score_paths(
    predicted: list[str] | set[str] | tuple[str, ...],
    ground_truth: list[str] | set[str] | tuple[str, ...],
    *,
    k: int = 10,
) -> PathSetScore:
    """Score predicted paths against curated GT paths."""
    if k < 1:
        raise ValueError("k must be >= 1")
    pred = _normalize(predicted)
    gt = set(_normalize(ground_truth))
    pred_set = set(pred)
    tp = len(pred_set & gt)
    fp = len(pred_set - gt)
    fn = len(gt - pred_set)
    counts = PathSetCounts(true_positive=tp, false_positive=fp, false_negative=fn)
    precision = tp / (tp + fp) if (tp + fp) > 0 else None
    recall = tp / (tp + fn) if (tp + fn) > 0 else None
    top_k = pred[:k]
    top_k_tp = len(set(top_k) & gt)
    precision_at_k = top_k_tp / min(k, len(top_k)) if top_k else None
    p_lo, p_hi = _wilson_interval(tp, tp + fp)
    r_lo, r_hi = _wilson_interval(tp, tp + fn)
    return PathSetScore(
        precision=precision,
        recall=recall,
        precision_at_k=precision_at_k,
        precision_ci_lower=p_lo,
        precision_ci_upper=p_hi,
        recall_ci_lower=r_lo,
        recall_ci_upper=r_hi,
        counts=counts,
        k=k,
        n_predicted=len(pred_set),
        n_ground_truth=len(gt),
    )


def aggregate_recall(
    case_scores: list[PathSetScore],
) -> tuple[float | None, int, int]:
    """Micro-average recall across cases: sum TP / sum (TP+FN)."""
    tp = sum(s.counts.true_positive for s in case_scores)
    denom = sum(s.counts.true_positive + s.counts.false_negative for s in case_scores)
    if denom <= 0:
        return None, tp, denom
    return tp / denom, tp, denom
