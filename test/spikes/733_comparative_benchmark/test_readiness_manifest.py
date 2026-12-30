"""Seam 4: #733 readiness is derived from evidence and remains INCONCLUSIVE."""

from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"


def test_benchmark_manifest_keeps_acceptance_inconclusive() -> None:
    manifest = json.loads(
        (OUT / "results" / "benchmark_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["acceptance_status"] == "INCONCLUSIVE"
    assert manifest["dual_review_capacity"] is False
    assert manifest["created_for_issue"] == "#733"
    assert manifest["spike_issue"] == "#734"
    pin = manifest.get("dataset_pin") or {}
    assert pin.get("ticket_count_claimed") in {589, None} or pin.get("status")
    if pin:
        assert pin.get("acceptance_grade") is False or pin.get("issue_pin_status")
    comparison = json.loads(
        (OUT / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
    )
    a_run = comparison["configurations"]["A"]
    assert a_run["status"] == "exploratory_partial"
    assert a_run["measured"] is True
    assert comparison["configurations"]["F"]["measured"] is False
    assert comparison["configurations"]["G"]["measured"] is False
    assert comparison["configurations"]["G+oasdiff"]["measured"] is False


def test_statistical_analysis_does_not_claim_acceptance() -> None:
    payload = json.loads(
        (OUT / "results" / "statistical_analysis.json").read_text(encoding="utf-8")
    )
    assert payload["status"] == "INCONCLUSIVE"
    assert payload["thresholds_relaxed"] is False
    html = (OUT / "comparative_dashboard.html").read_text(encoding="utf-8")
    assert "INCONCLUSIVE" in html
    assert "100%" not in html or "INCONCLUSIVE" in html


def test_missing_metrics_are_null_in_json() -> None:
    comparison = json.loads(
        (OUT / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
    )
    for config_id in ("F", "G", "G+oasdiff"):
        for metric in ("precision", "recall", "f1"):
            assert comparison["configurations"][config_id][metric] is None
    stats = json.loads(
        (OUT / "results" / "statistical_analysis.json").read_text(encoding="utf-8")
    )
    for metric in ("precision", "recall", "f1"):
        assert stats[metric] is None
