"""Seam 6: #371 fixture loads for harness smoke — no measured claim."""

from __future__ import annotations

from pathlib import Path

from spike608_contracts.scoring import score_paths

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE = REPO_ROOT / "test" / "fixtures" / "project_intelligence"


def test_371_fixture_tree_exists_for_harness_only() -> None:
    assert FIXTURE.is_dir()
    assert (FIXTURE / "v1").is_dir() or (FIXTURE / "loader.py").is_file()


def test_scorer_wires_on_synthetic_paths_without_measured_claim() -> None:
    # Harness smoke only — synthetic literals, not the 20-PR corpus.
    score = score_paths(["src/a.py"], ["src/a.py", "tests/test_a.py"])
    assert score.recall == 0.5
    assert score.n_ground_truth == 2
