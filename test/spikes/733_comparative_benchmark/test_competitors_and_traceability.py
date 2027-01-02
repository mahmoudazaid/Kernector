"""Seams 7–8: F1–F14 documentation registry and acceptance traceability."""

from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
COMP = REPO / "data" / "eval" / "spikes" / "734" / "competitors"


def test_competitor_matrix_records_documented_products_without_measured_claims() -> None:
    matrix = json.loads((COMP / "feature_matrix.json").read_text(encoding="utf-8"))
    assert set(matrix["competitors"]) >= {f"F{i}" for i in range(1, 15)}
    assert matrix["verification_date"] == "2026-12-30"
    assert matrix["measured_benchmark_results"] == "not_executed"
    comparison = json.loads(
        (OUT / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
    )
    for index in range(1, 15):
        competitor_id = f"F{index}"
        assert competitor_id in comparison["competitor_subconfigs"]
        row = comparison["competitor_subconfigs"][competitor_id]
        assert row["measured"] is False
        assert row["precision"] is None


def test_acceptance_traceability_stays_inconclusive() -> None:
    trace = json.loads(
        (OUT / "validation" / "acceptance_traceability.json").read_text(encoding="utf-8")
    )
    assert trace["issue"] == 733
    assert any(row["issue_733_status"] != "SATISFIED" for row in trace["criteria"])
    continuation = json.loads(
        (OUT / "validation" / "continuation_contract.json").read_text(encoding="utf-8")
    )
    assert continuation["do_not_close_issue"] is True
    stats = json.loads(
        (OUT / "results" / "statistical_analysis.json").read_text(encoding="utf-8")
    )
    assert stats["status"] == "INCONCLUSIVE"
    assert stats["eligible_core"] == 0
