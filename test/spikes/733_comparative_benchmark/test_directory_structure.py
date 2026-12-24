"""Canonical #733 deliverable layout after consolidation."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "data" / "eval" / "spikes" / "734" / "scripts" / "generate_733_report.py"
SPIKE_DELIV = REPO / "data" / "eval" / "spikes" / "734" / "deliverables"
OUT = SPIKE_DELIV / "733"

REQUIRED_FILES = (
    "README.md",
    "comparative_dashboard.html",
    "results/benchmark_manifest.json",
    "results/benchmark_execution_results.json",
    "results/configuration_comparison.json",
    "results/statistical_analysis.json",
    "results/current_results_manifest.json",
    "analysis/executive_summary.md",
    "analysis/architecture_recommendations.md",
    "analysis/architecture_tradeoffs.md",
    "analysis/competitive_advantage_report.md",
    "analysis/roadmap_recommendations.md",
    "analysis/failure_analysis.json",
    "validation/acceptance_traceability.json",
    "validation/continuation_contract.json",
    "validation/unblock_register.json",
)

REQUIRED_DIRS = (
    "results",
    "analysis",
    "validation",
    "rca",
    "runs",
    "history",
    "history/734",
    "history/previous_runs",
    "history/screenshots",
)


def _run_generator() -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GENERATOR)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )


def test_deliverables_root_contains_only_733() -> None:
    assert {path.name for path in SPIKE_DELIV.iterdir()} == {"733"}


def test_733_root_contains_only_readme_and_canonical_dashboard() -> None:
    proc = _run_generator()
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert {path.name for path in OUT.iterdir() if path.is_file()} == {
        "README.md",
        "comparative_dashboard.html",
    }
    assert not (OUT / "shopnova_benchmark_dashboard.html").exists()


def test_required_layout_and_history_directories_exist() -> None:
    proc = _run_generator()
    assert proc.returncode == 0, proc.stderr + proc.stdout
    for rel in REQUIRED_FILES:
        assert (OUT / rel).is_file(), rel
    for rel in REQUIRED_DIRS:
        assert (OUT / rel).is_dir(), rel
    assert {path.name for path in (OUT / "history").iterdir()} == {
        "734",
        "previous_runs",
        "screenshots",
    }
    assert (OUT / "history" / "734" / "competitive_dashboard.html").is_file()
    assert not any((OUT / "rca").glob("*.json"))
    assert (OUT / "rca" / "graphify").is_dir()
    assert (OUT / "rca" / "oasdiff").is_dir()
    assert (OUT / "rca" / "citation_grounding").is_dir()
