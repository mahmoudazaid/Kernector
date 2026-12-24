"""Seam 1: readiness manifest pins and Phase 1 INCONCLUSIVE status."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "data" / "eval" / "spikes" / "734" / "scripts" / "generate_733_report.py"
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"

SHOPNOVA_OBSERVED = "216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195"
SHOPNOVA_APPROVED = "5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58"
DRIFT = "corpus_hash_drift_awaiting_reapproval"


def _run_generator() -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GENERATOR)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )


def test_generator_writes_readiness_manifest_with_phase1_pins() -> None:
    proc = _run_generator()
    assert proc.returncode == 0, proc.stderr + proc.stdout
    manifest = json.loads((OUT / "results" / "benchmark_manifest.json").read_text(encoding="utf-8"))
    assert manifest["issue"] == 733
    assert manifest["phase"] == 2
    assert manifest["issue_completion"] == "open"
    assert manifest["phase1_is_not_issue_completion"] is True
    assert manifest["generator"] == "generate_733_report.py"
    assert manifest["report_version"] == 2
    assert manifest["acceptance_status"] == "INCONCLUSIVE"
    assert manifest["eligible_core"] == 0
    assert manifest["shopnova"]["corpus_sha256"] == SHOPNOVA_OBSERVED
    assert manifest["shopnova"]["approved_corpus_sha256"] == SHOPNOVA_APPROVED
    assert manifest["shopnova"]["integrity_status"] == DRIFT
    assert manifest["shopnova"]["ticket_count"] == 589
    assert manifest["protocol_gates"]["precision_lower_bound"] == 0.90
    assert manifest["protocol_gates"]["recall_lower_bound"] == 0.80
    assert manifest["generated_from_commit"]
    assert "source_type_counts" not in json.dumps(manifest)
