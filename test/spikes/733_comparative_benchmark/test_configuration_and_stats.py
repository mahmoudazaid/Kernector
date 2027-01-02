"""Seams 9–10: configuration inventory and statistical INCONCLUSIVE path."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import generate_to

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"

NULL_METRICS = (
    "precision",
    "recall",
    "f1",
)


def test_configuration_comparison_keeps_a_g_and_f1_f14_with_null_metrics(
    tmp_path: Path,
) -> None:
    dest = generate_to(tmp_path / "733")
    comparison = json.loads(
        (dest / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
    )
    configs = comparison["configurations"]
    for config_id in ("A", "B", "C", "D", "E", "H1", "H2", "F", "G", "G+oasdiff"):
        assert config_id in configs
        row = configs[config_id]
        for metric in NULL_METRICS:
            assert row[metric] is None
        if not row["measured"]:
            assert row["measured"] is False
    assert configs["A"]["status"] == "exploratory_partial"
    assert "#738" in configs["D"]["blocker"]
    measured_ids = [
        config_id
        for config_id in ("A", "B", "C", "D", "E", "H1", "H2")
        if configs[config_id]["measured"] is True
    ]
    assert "A" in measured_ids
    assert "D" in measured_ids
    assert configs["F"]["measured"] is False
    for index in range(1, 15):
        row = comparison["competitor_subconfigs"][f"F{index}"]
        assert row["measured"] is False
        for metric in NULL_METRICS:
            assert row[metric] is None


def test_statistical_analysis_is_inconclusive_without_ci() -> None:
    stats = json.loads(
        (OUT / "results" / "statistical_analysis.json").read_text(encoding="utf-8")
    )
    assert stats["status"] == "INCONCLUSIVE"
    assert stats["eligible_core"] == 0
    assert stats["thresholds_relaxed"] is False
    assert stats["ci95_precision"] is None
    assert stats["ci95_recall"] is None
    html = (OUT / "comparative_dashboard.html").read_text(encoding="utf-8")
    assert "INCONCLUSIVE" in html
    assert "N/A" in html or "null" in html
