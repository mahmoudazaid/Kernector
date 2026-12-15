"""Scoring: Wilson remains diagnostic; GO requires cluster bootstrap."""

from __future__ import annotations

from contracts.scoring import BinaryCounts, meets_phase1_targets, score_dimension


def test_perfect_large_sample_wilson_diagnostic_only() -> None:
    score = score_dimension(
        BinaryCounts(true_positive=100, false_positive=0, false_negative=0)
    )
    assert score.precision == 1.0
    assert score.recall == 1.0
    assert score.ci_method == "wilson"
    assert not meets_phase1_targets(score, require_cluster_bootstrap=True)
    assert meets_phase1_targets(score, require_cluster_bootstrap=False)


def test_point_estimate_high_but_ci_fails_small_sample() -> None:
    # 9/10 precision point = 0.90 but lower Wilson CI is below 0.90
    score = score_dimension(
        BinaryCounts(true_positive=9, false_positive=1, false_negative=1)
    )
    assert score.precision == 0.9
    assert score.precision_ci_lower is not None
    assert score.precision_ci_lower < 0.90
    assert not meets_phase1_targets(score, require_cluster_bootstrap=False)


def test_zero_predictions_does_not_meet_targets() -> None:
    score = score_dimension(
        BinaryCounts(true_positive=0, false_positive=0, false_negative=5)
    )
    assert score.precision is None
    assert not meets_phase1_targets(score, require_cluster_bootstrap=False)
