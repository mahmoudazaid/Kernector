"""Isolate #733 report-generator imports from production trees."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO_ROOT / "data" / "eval" / "spikes" / "734" / "scripts"
GENERATOR = _SCRIPTS / "generate_733_report.py"

for path in (_REPO_ROOT, _SCRIPTS):
    text = str(path)
    if text not in sys.path:
        sys.path.insert(0, text)

OUT = _REPO_ROOT / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"

ARTIFACT_RELPATHS = {
    "README.md": "README.md",
    "comparative_dashboard.html": "comparative_dashboard.html",
    "benchmark_manifest.json": "results/benchmark_manifest.json",
    "current_results_manifest.json": "results/current_results_manifest.json",
    "benchmark_execution_results.json": "results/benchmark_execution_results.json",
    "configuration_comparison.json": "results/configuration_comparison.json",
    "statistical_analysis.json": "results/statistical_analysis.json",
    "executive_summary.md": "analysis/executive_summary.md",
    "architecture_recommendations.md": "analysis/architecture_recommendations.md",
    "architecture_tradeoffs.md": "analysis/architecture_tradeoffs.md",
    "competitive_advantage_report.md": "analysis/competitive_advantage_report.md",
    "roadmap_recommendations.md": "analysis/roadmap_recommendations.md",
    "failure_analysis.json": "analysis/failure_analysis.json",
    "acceptance_traceability.json": "validation/acceptance_traceability.json",
    "continuation_contract.json": "validation/continuation_contract.json",
    "unblock_register.json": "validation/unblock_register.json",
}


def artifact(name: str) -> Path:
    """Return the canonical nested path for a generated #733 artifact."""
    return OUT / ARTIFACT_RELPATHS[name]


def generate_to(dest: Path) -> Path:
    """Generate #733 artifacts into *dest* without rewriting the canonical dashboard.

    Args:
        dest (Path): Temporary directory that receives generated artifacts.

    Returns:
        Path: The same *dest* path after a successful generator run.
    """
    dest.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [sys.executable, str(GENERATOR), "--out", str(dest)],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return dest
