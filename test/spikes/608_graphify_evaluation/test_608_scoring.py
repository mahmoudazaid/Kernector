"""Seam 3: recall / precision / Precision@K golden literals."""

from __future__ import annotations

from spike608_contracts.scoring import aggregate_recall, score_paths


def test_perfect_overlap_recall_and_precision() -> None:
    score = score_paths(["a.py", "b.py"], ["b.py", "a.py"], k=10)
    assert score.recall == 1.0
    assert score.precision == 1.0
    assert score.counts.true_positive == 2


def test_precision_at_k_uses_ranked_prefix() -> None:
    # Worked example: first 2 of top-3 ranked predictions are hits → P@3 = 2/3
    # Full-set recall remains 1.0 because hit3 is still predicted (rank 4).
    score = score_paths(
        ["hit1.py", "hit2.py", "miss.py", "hit3.py"],
        ["hit1.py", "hit2.py", "hit3.py"],
        k=3,
    )
    assert score.precision_at_k == pytest_approx_2_3()
    assert score.recall == 1.0
    assert score.precision == 0.75


def pytest_approx_2_3() -> float:
    return 2.0 / 3.0


def test_aggregate_micro_recall() -> None:
    s1 = score_paths(["a.py"], ["a.py", "b.py"])  # recall 0.5
    s2 = score_paths(["c.py"], ["c.py"])  # recall 1.0
    agg, tp, denom = aggregate_recall([s1, s2])
    assert tp == 2
    assert denom == 3
    assert agg == pytest_approx_2_3()
