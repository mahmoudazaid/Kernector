"""Seams 6-7: F1-F13 evidence revalidation and dual acceptance statuses."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "data" / "eval" / "spikes" / "734" / "scripts" / "generate_733_report.py"
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
COMP = REPO / "data" / "eval" / "spikes" / "734" / "competitors"

ORIGINAL_ACS = (
    "All required dependencies verified",
    "All eligible configurations executed",
    "Blocked configurations documented with explicit reasons",
    "Results reproducible from pinned inputs",
    "Existing #734 statistical gates applied without relaxation",
    "Competitor evidence matrix updated",
    "Hands-on and documentation-based results clearly separated",
    "Graphify incremental value quantified",
    "oasdiff incremental value quantified",
    "RAG retention or replacement recommendation justified",
    "Competitive differentiation supported by evidence",
    "Minimum effective architecture identified",
    "Consolidated dashboard and executive summary delivered",
    "Roadmap recommendations linked to existing backlog items",
    "No duplicate benchmark tickets or PRs",
    "Owner reviews and approves the final conclusions",
)


def _run_generator() -> None:
    proc = subprocess.run(
        [sys.executable, str(GENERATOR)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_competitor_matrix_keeps_f1_f13_urls_and_not_executed_measurements() -> None:
    _run_generator()
    matrix = json.loads((COMP / "feature_matrix.json").read_text(encoding="utf-8"))
    recs = json.loads((COMP / "market_entry_recommendations.json").read_text(encoding="utf-8"))
    evidence = (COMP / "EVIDENCE.md").read_text(encoding="utf-8")
    comparison = json.loads(
        (OUT / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
    )
    assert matrix["measured_benchmark_results"] == "not_executed"
    assert matrix["verification_date"] == "2026-12-15"
    for i in range(1, 14):
        cid = f"F{i}"
        assert cid in matrix["competitors"]
        assert matrix["competitors"][cid]["official_url"]
        assert cid in evidence
    unknown_kept = False
    for competitor in matrix["competitors"].values():
        for cell in competitor["capabilities"].values():
            if cell["status"] == "UNKNOWN":
                unknown_kept = True
                assert cell["status"] != "VERIFIED_UNSUPPORTED"
    assert unknown_kept
    assert recs["candidates"]
    note = comparison["competitor_scope_note"]
    assert "F1–F10" in note or "F1-F10" in note
    assert "F1–F13" in note or "F1-F13" in note
    assert comparison["hands_on_status"] == "INCONCLUSIVE"


def test_acceptance_traceability_records_phase1_and_issue_statuses() -> None:
    _run_generator()
    trace = json.loads(
        (OUT / "validation" / "acceptance_traceability.json").read_text(encoding="utf-8")
    )
    rows = {row["criterion"]: row for row in trace["criteria"]}
    for criterion in ORIGINAL_ACS:
        assert criterion in rows
        assert rows[criterion]["phase1_status"] in {"SATISFIED", "BLOCKED", "PENDING"}
        assert rows[criterion]["issue_733_status"] in {"SATISFIED", "BLOCKED", "PENDING"}
    assert rows["Results reproducible from pinned inputs"]["issue_733_status"] != "SATISFIED"
    assert rows["Consolidated dashboard and executive summary delivered"]["issue_733_status"] != "SATISFIED"
    assert rows["All eligible configurations executed"]["phase1_status"] == "BLOCKED"
    continuation = json.loads(
        (OUT / "validation" / "continuation_contract.json").read_text(encoding="utf-8")
    )
    assert continuation["issue"] == 733
    assert continuation["report_version"] == 2
    assert continuation["history_path"] == (
        "data/eval/spikes/734/deliverables/733/history/previous_runs/phase1"
    )
    unblock = json.loads(
        (OUT / "validation" / "unblock_register.json").read_text(encoding="utf-8")
    )
    for uid in ("U1", "U2", "U3", "U4", "U5", "U6", "U7"):
        assert uid in unblock["items"]
        assert unblock["items"][uid]["phase1_status"] == "BLOCKED"
