"""Seam 8: generate_733_report.py is the deterministic writer of #733 artifacts."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "data" / "eval" / "spikes" / "734" / "scripts" / "generate_733_report.py"
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
SPIKE_DELIV = REPO / "data" / "eval" / "spikes" / "734" / "deliverables"

REQUIRED = (
    "README.md",
    "results/benchmark_manifest.json",
    "results/configuration_comparison.json",
    "results/benchmark_execution_results.json",
    "results/statistical_analysis.json",
    "analysis/failure_analysis.json",
    "analysis/architecture_tradeoffs.md",
    "analysis/competitive_advantage_report.md",
    "analysis/architecture_recommendations.md",
    "analysis/roadmap_recommendations.md",
    "analysis/executive_summary.md",
    "comparative_dashboard.html",
    "validation/acceptance_traceability.json",
    "validation/unblock_register.json",
    "validation/continuation_contract.json",
)

HISTORY_734 = OUT / "history" / "734"
PROTECTED_734 = (
    "benchmark_results.json",
    "competitive_dashboard.html",
    "executive_summary.md",
    "dashboard_data.json",
)


def _digest_tree(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _run_generator() -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GENERATOR)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )


def test_generator_is_byte_identical_across_two_runs() -> None:
    first = _run_generator()
    assert first.returncode == 0, first.stderr + first.stdout
    before = _digest_tree(OUT)
    second = _run_generator()
    assert second.returncode == 0, second.stderr + second.stdout
    after = _digest_tree(OUT)
    assert before == after
    for name in REQUIRED:
        assert (OUT / name).is_file()
        text = (OUT / name).read_bytes()
        assert text.endswith(b"\n")
    proc = _run_generator()
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert not (OUT / "shopnova_benchmark_dashboard.html").exists()
    html = (OUT / "comparative_dashboard.html").read_text(encoding="utf-8")
    assert "citations=35/76" in html or "35/76" in html
    assert "citations=4/82" not in html


def test_legacy_root_and_flat_rca_paths_are_absent() -> None:
    proc = _run_generator()
    assert proc.returncode == 0, proc.stderr + proc.stdout
    root_files = {path.name for path in OUT.iterdir() if path.is_file()}
    assert root_files == {"README.md", "comparative_dashboard.html"}
    for name in (
        "executive_summary.md",
        "architecture_recommendations.md",
        "competitive_advantage_report.md",
        "acceptance_traceability.json",
        "benchmark_manifest.json",
        "shopnova_benchmark_dashboard.html",
    ):
        assert not (OUT / name).exists()
    assert not (OUT / "rca" / "hybrid_shared_capabilities.json").exists()
    assert not (OUT / "rca" / "config_c_isolation.json").exists()
    assert (OUT / "rca" / "oasdiff" / "hybrid_shared_capabilities.json").is_file()
    assert (OUT / "rca" / "graphify" / "config_c_isolation.json").is_file()
    historical = (
        OUT
        / "history"
        / "previous_runs"
        / "2026-12-22-post-recovery-baseline"
        / "executive_summary.md"
    )
    assert "4/82" in historical.read_text(encoding="utf-8")


def test_generator_does_not_overwrite_existing_734_deliverables() -> None:
    before = {
        name: hashlib.sha256((HISTORY_734 / name).read_bytes()).hexdigest()
        for name in PROTECTED_734
    }
    proc = _run_generator()
    assert proc.returncode == 0, proc.stderr + proc.stdout
    after = {
        name: hashlib.sha256((HISTORY_734 / name).read_bytes()).hexdigest()
        for name in PROTECTED_734
    }
    assert before == after
    assert not (SPIKE_DELIV / "competitive_dashboard.html").exists()
    assert not (SPIKE_DELIV / "benchmark_results.json").exists()
