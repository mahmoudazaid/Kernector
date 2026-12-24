"""Seams 3-4: A-G/F statuses, null metrics, unrelaxed PROTOCOL gates."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "data" / "eval" / "spikes" / "734" / "scripts" / "generate_733_report.py"
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"

NULL_METRICS = ("precision", "recall", "f1", "ci95_precision", "ci95_recall")


def _run_generator() -> None:
    proc = subprocess.run(
        [sys.executable, str(GENERATOR)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_configuration_comparison_keeps_a_g_and_f1_f13_with_null_metrics() -> None:
    _run_generator()
    comparison = json.loads(
        (OUT / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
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
    assert "unwired" not in configs["D"]["blocker"].lower()
    assert "#738" in configs["E"]["blocker"]
    assert "unwired" not in configs["E"]["blocker"].lower()
    assert "#731" in configs["B"]["blocker"]
    assert "#608" in configs["B"]["blocker"]
    assert "#731" in configs["C"]["blocker"]
    assert "#731" in configs["H1"]["blocker"]
    assert "#731" in configs["H2"]["blocker"]
    assert configs["G"]["status"] == "blocked_stub"
    assert comparison["unsupported_is_not_failure"] is True
    f_subs = comparison["competitor_subconfigs"]
    for i in range(1, 14):
        assert f"F{i}" in f_subs
    assert f_subs["F11"]["id"] == "F11"
    assert f_subs["F13"]["id"] == "F13"


def test_statistical_analysis_keeps_unrelaxed_protocol_gates_and_null_scores() -> None:
    _run_generator()
    stats = json.loads(
        (OUT / "results" / "statistical_analysis.json").read_text(encoding="utf-8")
    )
    assert stats["precision_lower_bound"] == 0.90
    assert stats["recall_lower_bound"] == 0.80
    assert stats["thresholds_relaxed"] is False
    assert stats["precision"] is None
    assert stats["recall"] is None
    assert stats["f1"] is None
    assert stats["ci95_precision"] is None
    assert stats["ci95_recall"] is None
    assert stats["sample_size"] == 0
    assert stats["status"] == "INCONCLUSIVE"
