"""Code scorers for workloads B and C."""

from __future__ import annotations

import json
from pathlib import Path

from spikes.langfuse_poc.scorers import score_routing, score_test_design

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data" / "eval" / "spikes" / "599"


def test_test_design_scores_perfect_on_frozen_fixture() -> None:
    payload = json.loads((DATA / "outputs" / "workload_b.json").read_text())
    gold = json.loads((DATA / "gold_test_design.json").read_text())
    scores = score_test_design(
        payload["draft"], payload["generated_cases"], gold
    )
    assert scores["candidate_recall"] == 1.0
    assert scores["candidate_precision"] == 1.0
    assert scores["required_field_rate"] == 1.0
    assert scores["generated_coverage"] == 1.0


def test_routing_scores_perfect_on_gold() -> None:
    gold = json.loads((DATA / "gold_routing.json").read_text())
    decisions = [
        {
            "id": c["id"],
            "kind": c["expected_kind"],
            "reason": c["expected_reason"],
        }
        for c in gold["cases"]
    ]
    scores = score_routing(decisions, gold)
    assert scores["routing_accuracy"] == 1.0
