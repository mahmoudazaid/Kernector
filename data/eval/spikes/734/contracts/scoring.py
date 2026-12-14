"""Scoring helpers for #734 — precision/recall with optional Wilson lower CI."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class BinaryCounts:
    """Confusion counts for one dimension."""

    true_positive: int
    false_positive: int
    false_negative: int


@dataclass(frozen=True)
class DimensionScore:
    """Point estimates and lower 95% Wilson CI bounds."""

    precision: float | None
    recall: float | None
    precision_ci_lower: float | None
    recall_ci_lower: float | None
    counts: BinaryCounts


def _wilson_lower(successes: int, trials: int, z: float = 1.96) -> float | None:
    if trials <= 0:
        return None
    p = successes / trials
    z2 = z * z
    denom = 1.0 + z2 / trials
    centre = p + z2 / (2.0 * trials)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * trials)) / trials)
    return max(0.0, (centre - margin) / denom)


def score_dimension(counts: BinaryCounts) -> DimensionScore:
    """Compute precision/recall and lower 95% Wilson bounds."""
    pred_pos = counts.true_positive + counts.false_positive
    actual_pos = counts.true_positive + counts.false_negative
    precision = (
        counts.true_positive / pred_pos if pred_pos > 0 else None
    )
    recall = (
        counts.true_positive / actual_pos if actual_pos > 0 else None
    )
    return DimensionScore(
        precision=precision,
        recall=recall,
        precision_ci_lower=_wilson_lower(counts.true_positive, pred_pos),
        recall_ci_lower=_wilson_lower(counts.true_positive, actual_pos),
        counts=counts,
    )


def meets_phase1_targets(
    score: DimensionScore,
    *,
    precision_floor: float = 0.90,
    recall_floor: float = 0.80,
) -> bool:
    """Statistical GO uses lower CI bounds, not point estimates alone."""
    if score.precision_ci_lower is None or score.recall_ci_lower is None:
        return False
    return (
        score.precision_ci_lower >= precision_floor
        and score.recall_ci_lower >= recall_floor
    )
