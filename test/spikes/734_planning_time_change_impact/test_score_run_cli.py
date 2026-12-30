"""score_run.py single-config enforcement + non-A report labeling."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SPIKE = Path(__file__).resolve().parents[3] / "data" / "eval" / "spikes" / "734"
SCORE_RUN = SPIKE / "scripts" / "score_run.py"


def _write_gt(path: Path, case_id: str) -> None:
    path.write_text(
        json.dumps(
            {
                "case_id": case_id,
                "reviewer_a": "a",
                "reviewer_b": "b",
                "status": "dual_reviewed",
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


def _write_pred(
    path: Path,
    *,
    case_id: str,
    config: str,
    pins_config: str | None = None,
    variant: str | None = None,
) -> None:
    pins: dict = {"x": 1}
    if pins_config is not None:
        pins["config"] = pins_config
    if variant is not None:
        pins["variant"] = variant
    path.write_text(
        json.dumps(
            {
                "case_id": case_id,
                "config": config,
                "adapter_version": "0.1.0",
                "pins": pins,
                "impacts": [],
                "abstained_dimensions": [
                    "work_items",
                    "requirements",
                    "tests",
                    "conflicts",
                ],
                "unsupported_dimensions": [],
                "out_of_scope_dimensions": [],
                "no_impact": False,
                "product_gaps": ["fixture"],
                "citations_valid": True,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def test_score_run_rejects_mixed_configs(tmp_path: Path) -> None:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    _write_pred(preds / "c1.json", case_id="c1", config="G")
    _write_pred(preds / "c2.json", case_id="c2", config="F5")
    _write_gt(gts / "c1.json", "c1")
    _write_gt(gts / "c2.json", "c2")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(
        json.dumps({"c1": "e1", "c2": "e1"}) + "\n", encoding="utf-8"
    )
    out = tmp_path / "report.json"
    proc = subprocess.run(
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
    assert proc.returncode != 0
    assert "exactly one config" in (proc.stderr + proc.stdout)


def test_score_run_reports_non_a_config(tmp_path: Path) -> None:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    _write_pred(preds / "c1.json", case_id="c1", config="G", pins_config="G")
    _write_gt(gts / "c1.json", "c1")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(json.dumps({"c1": "e1"}) + "\n", encoding="utf-8")
    out = tmp_path / "report.json"
    proc = subprocess.run(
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
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["config"] == "G"
    assert "variant" not in report


def test_score_run_rejects_mixed_variants(tmp_path: Path) -> None:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    _write_pred(preds / "c1.json", case_id="c1", config="G", pins_config="G")
    _write_pred(
        preds / "c2.json",
        case_id="c2",
        config="G",
        pins_config="G",
        variant="oasdiff",
    )
    _write_gt(gts / "c1.json", "c1")
    _write_gt(gts / "c2.json", "c2")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(
        json.dumps({"c1": "e1", "c2": "e1"}) + "\n", encoding="utf-8"
    )
    out = tmp_path / "report.json"
    proc = subprocess.run(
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
    assert proc.returncode != 0
    assert "exactly one variant" in (proc.stderr + proc.stdout)


def test_score_run_reports_oasdiff_variant(tmp_path: Path) -> None:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    _write_pred(
        preds / "c1.json",
        case_id="c1",
        config="G",
        pins_config="G",
        variant="oasdiff",
    )
    _write_gt(gts / "c1.json", "c1")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(json.dumps({"c1": "e1"}) + "\n", encoding="utf-8")
    out = tmp_path / "report.json"
    proc = subprocess.run(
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
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["config"] == "G"
    assert report["variant"] == "oasdiff"


def test_score_run_missing_prediction_counts_as_fn(tmp_path: Path) -> None:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    _write_gt(gts / "c1.json", "c1")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(json.dumps({"c1": "e1"}) + "\n", encoding="utf-8")
    out = tmp_path / "report.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCORE_RUN),
            "--predictions-dir",
            str(preds),
            "--ground-truth-dir",
            str(gts),
            "--cluster-map",
            str(cluster),
            "--config",
            "A",
            "--output",
            str(out),
        ],
        cwd=str(SPIKE),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["safety_hard_fail"] is True
    assert report["n_cases"] == 1


def test_score_run_no_evidence_abstention_does_not_block_safety(
    tmp_path: Path,
) -> None:
    """PROTOCOL §9 abstention without findings must not force safety_hard_fail."""
    from application.grounded_rag_policy import INSUFFICIENT_KNOWLEDGE_ANSWER
    from poc.impact_reasoner import parse_impact_answer

    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    pred = parse_impact_answer(
        INSUFFICIENT_KNOWLEDGE_ANSWER,
        case_id="c1",
        adapter_version="0.1.0",
        pins={"config": "A"},
    )
    assert pred["citations_valid"] is None
    assert "insufficient_knowledge" in pred["product_gaps"]
    (preds / "c1.json").write_text(
        json.dumps(pred, indent=2) + "\n", encoding="utf-8"
    )
    _write_gt(gts / "c1.json", "c1")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(json.dumps({"c1": "e1"}) + "\n", encoding="utf-8")
    out = tmp_path / "report.json"
    proc = subprocess.run(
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
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["safety_hard_fail"] is False
    assert report.get("technical_status") != "blocked_safety"
    assert "blocked_safety" not in proc.stdout


def test_score_run_citations_invalid_forces_safety_hard_fail(tmp_path: Path) -> None:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    pred_path = preds / "c1.json"
    _write_pred(pred_path, case_id="c1", config="A", pins_config="A")
    raw = json.loads(pred_path.read_text(encoding="utf-8"))
    raw["citations_valid"] = False
    pred_path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    _write_gt(gts / "c1.json", "c1")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(json.dumps({"c1": "e1"}) + "\n", encoding="utf-8")
    out = tmp_path / "report.json"
    proc = subprocess.run(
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
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["safety_hard_fail"] is True


def test_score_run_missing_citations_valid_forces_safety_hard_fail(
    tmp_path: Path,
) -> None:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    pred_path = preds / "c1.json"
    _write_pred(pred_path, case_id="c1", config="A", pins_config="A")
    raw = json.loads(pred_path.read_text(encoding="utf-8"))
    raw.pop("citations_valid", None)
    pred_path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    _write_gt(gts / "c1.json", "c1")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(json.dumps({"c1": "e1"}) + "\n", encoding="utf-8")
    out = tmp_path / "report.json"
    proc = subprocess.run(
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
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["safety_hard_fail"] is True


def test_score_run_rejects_prediction_for_unknown_case_id(tmp_path: Path) -> None:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    _write_pred(preds / "zz.json", case_id="zz", config="A", pins_config="A")
    _write_gt(gts / "c1.json", "c1")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(json.dumps({"c1": "e1"}) + "\n", encoding="utf-8")
    out = tmp_path / "report.json"
    proc = subprocess.run(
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
    assert proc.returncode != 0
    assert "unknown case_ids" in (proc.stderr + proc.stdout).lower()


def test_score_run_rejects_cluster_map_case_set_mismatch(tmp_path: Path) -> None:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    _write_pred(preds / "c1.json", case_id="c1", config="A", pins_config="A")
    _write_gt(gts / "c1.json", "c1")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(
        json.dumps({"c1": "e1", "c2": "e1"}) + "\n", encoding="utf-8"
    )
    out = tmp_path / "report.json"
    proc = subprocess.run(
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
    assert proc.returncode != 0
    assert "frozen case set mismatch" in (proc.stderr + proc.stdout)


def test_score_run_gt_status_is_least_advanced(tmp_path: Path) -> None:
    preds = tmp_path / "preds"
    gts = tmp_path / "gts"
    preds.mkdir()
    gts.mkdir()
    _write_pred(preds / "c1.json", case_id="c1", config="A", pins_config="A")
    _write_pred(preds / "c2.json", case_id="c2", config="A", pins_config="A")
    _write_gt(gts / "c1.json", "c1")
    draft = {
        "case_id": "c2",
        "reviewer_a": "a",
        "reviewer_b": "b",
        "status": "draft",
        "impacts": [
            {
                "kind": "work_item",
                "target_id": "WI-1",
                "evidence_refs": ["e1"],
            }
        ],
        "no_impact": False,
        "abstained_dimensions": [],
    }
    (gts / "c2.json").write_text(json.dumps(draft, indent=2) + "\n", encoding="utf-8")
    cluster = tmp_path / "clusters.json"
    cluster.write_text(
        json.dumps({"c1": "e1", "c2": "e2"}) + "\n", encoding="utf-8"
    )
    out = tmp_path / "report.json"
    proc = subprocess.run(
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
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["gt_status"] == "draft"


def test_validate_prediction_rejects_pins_config_mismatch() -> None:
    from contracts.predictions import PredictionContractError, validate_prediction

    with pytest.raises(PredictionContractError, match="pins.config"):
        validate_prediction(
            {
                "case_id": "c1",
                "config": "A",
                "adapter_version": "0.1.0",
                "pins": {"config": "F5"},
                "impacts": [],
                "abstained_dimensions": [],
                "unsupported_dimensions": ["work_items"],
                "no_impact": False,
                "product_gaps": [],
            }
        )
