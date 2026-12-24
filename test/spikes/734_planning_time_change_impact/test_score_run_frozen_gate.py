"""score_run.py must not emit Precision/Recall/F1 without frozen dual-reviewed GT."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SPIKE = Path(__file__).resolve().parents[3] / "data" / "eval" / "spikes" / "734"
SCORE_RUN = SPIKE / "scripts" / "score_run.py"


def _write_gt(path: Path, case_id: str, status: str) -> None:
    path.write_text(
        json.dumps(
            {
                "case_id": case_id,
                "reviewer_a": "reviewer-a",
                "reviewer_b": "reviewer-b",
                "status": status,
                "impacts": [
                    {
                        "kind": "work_item",
                        "target_id": "WI-1",
                        "evidence_refs": ["e1"],
                    }
                ],
                "no_impact": False,
                "abstained_dimensions": [],
                "evidence_refs": ["e1"],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _write_pred(path: Path, case_id: str) -> None:
    path.write_text(
        json.dumps(
            {
                "case_id": case_id,
                "config": "A",
                "adapter_version": "0.1.0",
                "pins": {"config": "A"},
                "impacts": [
                    {
                        "kind": "work_item",
                        "target_id": "WI-1",
                        "evidence_refs": ["e1"],
                    }
                ],
                "abstained_dimensions": [],
                "unsupported_dimensions": [],
                "out_of_scope_dimensions": [],
                "no_impact": False,
                "product_gaps": [],
                "citations_valid": True,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _run(tmp_path: Path, status: str) -> subprocess.CompletedProcess[str]:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    _write_pred(preds / "c1.json", "c1")
    _write_gt(gts / "c1.json", "c1", status)
    cluster = tmp_path / "clusters.json"
    cluster.write_text(json.dumps({"c1": "e1"}) + "\n", encoding="utf-8")
    out = tmp_path / "report.json"
    return subprocess.run(
        [
            sys.executable,
            str(SCORE_RUN),
            "--predictions-dir",
            str(preds),
            "--ground-truth-dir",
            str(gts),
            "--cluster-map",
            str(cluster),
            "--output",
            str(out),
        ],
        cwd=str(SPIKE),
        capture_output=True,
        text=True,
        check=False,
    )


def test_score_run_refuses_precision_without_frozen_gt(tmp_path: Path) -> None:
    proc = _run(tmp_path, "dual_reviewed")
    assert proc.returncode != 0
    assert "frozen" in (proc.stderr + proc.stdout).lower()
    assert not (tmp_path / "report.json").exists() or json.loads(
        (tmp_path / "report.json").read_text(encoding="utf-8")
    ).get("precision_ci_lower") is None


def test_score_run_allows_frozen_dual_reviewed_gt(tmp_path: Path) -> None:
    proc = _run(tmp_path, "frozen")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["gt_status"] == "frozen"
    assert "precision_ci_lower" in report
