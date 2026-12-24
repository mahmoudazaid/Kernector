"""Phase 2 generator consumes measured run artifacts and preserves Phase 1 history."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "data" / "eval" / "spikes" / "734" / "scripts" / "generate_733_report.py"
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
HISTORY = OUT / "history" / "previous_runs" / "phase1"
RUNS = OUT / "runs"


def _run_generator() -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GENERATOR)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )


def test_phase1_history_keeps_unmeasured_null_metrics() -> None:
    comparison = json.loads(
        (HISTORY / "configuration_comparison.json").read_text(encoding="utf-8")
    )
    for config_id in ("A", "B", "C", "D", "E", "F", "G"):
        row = comparison["configurations"][config_id]
        assert row["measured"] is False
        assert row["precision"] is None
        assert row["recall"] is None
        assert row["f1"] is None
    manifest = json.loads((HISTORY / "benchmark_manifest.json").read_text(encoding="utf-8"))
    assert manifest["phase"] == 1
    assert manifest["report_version"] == 1


def test_generator_does_not_overwrite_phase1_history() -> None:
    before = {
        str(path.relative_to(HISTORY)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(HISTORY.rglob("*"))
        if path.is_file()
    }
    proc = _run_generator()
    assert proc.returncode == 0, proc.stderr + proc.stdout
    after = {
        str(path.relative_to(HISTORY)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(HISTORY.rglob("*"))
        if path.is_file()
    }
    assert before == after


def test_current_reports_are_phase2_and_keep_nulls_without_runs() -> None:
    proc = _run_generator()
    assert proc.returncode == 0, proc.stderr + proc.stdout
    manifest = json.loads(
        (OUT / "results" / "benchmark_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["phase"] == 2
    assert manifest["report_version"] == 2
    assert manifest["issue_completion"] == "open"
    comparison = json.loads(
        (OUT / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
    )
    for config_id in ("A", "B", "C", "D", "E", "F", "G"):
        row = comparison["configurations"][config_id]
        assert row["precision"] is None
        assert row["recall"] is None
        assert row["f1"] is None
    assert "unwired" not in comparison["configurations"]["D"]["blocker"].lower()
    assert "unwired" not in comparison["configurations"]["E"]["blocker"].lower()


def test_generator_consumes_measured_exploratory_run_artifacts(tmp_path: Path) -> None:
    RUNS.mkdir(parents=True, exist_ok=True)
    exploratory = RUNS / "exploratory"
    exploratory.mkdir(exist_ok=True)
    artifact = exploratory / "D.json"
    payload = {
        "config": "D",
        "mode": "exploratory",
        "acceptance_grade": False,
        "measured": True,
        "sample_size": 2,
        "latency_p50_ms": 41,
        "latency_p95_ms": 55,
        "cost_per_analysis_usd": None,
        "precision": None,
        "recall": None,
        "f1": None,
        "status": "EXPLORATORY",
        "finding_count": 3,
    }
    previous = artifact.read_bytes() if artifact.exists() else None
    artifact.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    try:
        proc = _run_generator()
        assert proc.returncode == 0, proc.stderr + proc.stdout
        comparison = json.loads(
            (OUT / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
        )
        row = comparison["configurations"]["D"]
        assert row["measured"] is True
        assert row["sample_size"] == 2
        assert row["latency_p50_ms"] == 41
        assert row["precision"] is None
        html = (OUT / "comparative_dashboard.html").read_text(encoding="utf-8")
        assert "41" in html
        execution = json.loads(
            (OUT / "results" / "benchmark_execution_results.json").read_text(encoding="utf-8")
        )
        assert execution["modes"]["exploratory"]["executed"] is True
        assert execution["modes"]["acceptance"]["status"] == "INCONCLUSIVE"
    finally:
        if previous is None:
            if artifact.exists():
                artifact.unlink()
        else:
            artifact.write_bytes(previous)
        if exploratory.exists() and not any(exploratory.iterdir()):
            exploratory.rmdir()
        if RUNS.exists() and not any(RUNS.iterdir()):
            RUNS.rmdir()
        _run_generator()
