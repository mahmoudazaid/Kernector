"""Seam 6: measured artifacts must not be rewritten by later report generation."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import generate_to

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
RUNS = OUT / "runs" / "exploratory"


def test_phase2_does_not_rewrite_existing_history_archive(tmp_path: Path) -> None:
    historical = (
        OUT
        / "history"
        / "previous_runs"
        / "2026-12-22-post-recovery-baseline"
        / "executive_summary.md"
    )
    before = historical.read_text(encoding="utf-8")
    generate_to(tmp_path / "733")
    after = historical.read_text(encoding="utf-8")
    assert after == before


def test_measured_config_artifact_is_consumed_not_invented(tmp_path: Path) -> None:
    marker = RUNS / "D.json"
    assert marker.is_file()
    run = json.loads(marker.read_text(encoding="utf-8"))
    assert run["config"] == "D"
    assert run["mode"] == "exploratory"
    assert run["measured"] is True
    dest = generate_to(tmp_path / "733")
    comparison = json.loads(
        (dest / "results" / "configuration_comparison.json").read_text(
            encoding="utf-8"
        )
    )
    assert comparison["configurations"]["D"]["measured"] is True
    assert comparison["configurations"]["D"]["precision"] is None
    stats = json.loads(
        (dest / "results" / "statistical_analysis.json").read_text(encoding="utf-8")
    )
    assert stats["thresholds_relaxed"] is False
    execution = json.loads(
        (dest / "results" / "benchmark_execution_results.json").read_text(
            encoding="utf-8"
        )
    )
    assert execution["configurations"]["D"]["measured"] is True
