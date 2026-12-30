"""capture_manual_baseline.py: batch-first, no overwrite, path escape."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SPIKE = Path(__file__).resolve().parents[3] / "data" / "eval" / "spikes" / "734"
CAPTURE = SPIKE / "scripts" / "capture_manual_baseline.py"


def _record(record_id: str = "mb-1") -> dict:
    return {
        "record_id": record_id,
        "case_id": "synth-case-001",
        "reviewer_id": "rev-a",
        "condition": "manual",
        "order_index": 0,
        "reviewer_experience_band": "intermediate",
        "timings_minutes": {
            "impact_analysis": 45.0,
            "verification_correction": 10.0,
            "missed_impact_investigation": 5.0,
            "false_positive_investigation": 2.0,
        },
        "quality": {
            "missed_impacts_count": 1,
            "false_positives_investigated_count": 0,
        },
        "cost_per_analysis": 120.0,
        "notes": "synthetic",
    }


def test_batch_validation_before_any_write(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    inp = tmp_path / "batch.json"
    inp.write_text(
        json.dumps([_record("ok-1"), {"record_id": "bad"}]) + "\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(CAPTURE),
            "--input",
            str(inp),
            "--output-dir",
            str(out_dir),
        ],
        cwd=str(SPIKE),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert not out_dir.exists() or list(out_dir.glob("*.json")) == []


def test_refuses_overwrite(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    existing = out_dir / "mb-1.json"
    existing.write_text("{}\n", encoding="utf-8")
    inp = tmp_path / "one.json"
    inp.write_text(json.dumps(_record("mb-1")) + "\n", encoding="utf-8")
    proc = subprocess.run(
        [
            sys.executable,
            str(CAPTURE),
            "--input",
            str(inp),
            "--output-dir",
            str(out_dir),
        ],
        cwd=str(SPIKE),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "overwrite" in (proc.stderr + proc.stdout).lower()


def test_rejects_duplicate_record_id_in_batch(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    inp = tmp_path / "dup.json"
    inp.write_text(
        json.dumps([_record("d"), _record("d")]) + "\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(CAPTURE),
            "--input",
            str(inp),
            "--output-dir",
            str(out_dir),
        ],
        cwd=str(SPIKE),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "duplicate" in (proc.stderr + proc.stdout).lower()
    assert not out_dir.exists() or list(out_dir.glob("*.json")) == []


def test_rejects_path_escape_record_id(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    inp = tmp_path / "escape.json"
    bad = _record("../escape")
    inp.write_text(json.dumps(bad) + "\n", encoding="utf-8")
    proc = subprocess.run(
        [
            sys.executable,
            str(CAPTURE),
            "--input",
            str(inp),
            "--output-dir",
            str(out_dir),
        ],
        cwd=str(SPIKE),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "escape" in (proc.stderr + proc.stdout).lower() or "path" in (
        proc.stderr + proc.stdout
    ).lower()
