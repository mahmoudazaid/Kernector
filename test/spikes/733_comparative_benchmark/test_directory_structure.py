"""Seam 1: #733 deliverable directory-structure contract."""

from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
COMP = REPO / "data" / "eval" / "spikes" / "734" / "competitors"
SPIKE_DELIV = REPO / "data" / "eval" / "spikes" / "734" / "deliverables"
PROTECTED_734_RUN = "734-t162u-20261227T113613Z"


def test_733_root_contains_only_readme_and_dashboard() -> None:
    names = {path.name for path in OUT.iterdir() if path.is_file()}
    assert names == {
        "README.md",
        "comparative_dashboard.html",
        "native_agent_comparative_dashboard.html",
    }


def test_733_has_no_competitor_analysis_or_validation_duplicates() -> None:
    assert not (OUT / "competitors").exists()
    assert not (COMP / "comparison").exists()
    for dirname in ("analysis", "validation", "rca", "runs", "results", "history"):
        nested = OUT / dirname
        if nested.exists():
            assert nested.is_dir()


def test_canonical_733_artifacts_live_in_mandated_folders() -> None:
    assert (OUT / "results" / "current_results_manifest.json").is_file()
    assert (OUT / "results" / "benchmark_manifest.json").is_file()
    assert (OUT / "results" / "configuration_comparison.json").is_file()
    assert (OUT / "results" / "statistical_analysis.json").is_file()
    assert (OUT / "results" / "private_corpus_meta.json").is_file()
    assert (OUT / "analysis" / "executive_summary.md").is_file()
    assert (OUT / "analysis" / "architecture_recommendations.md").is_file()
    assert (OUT / "analysis" / "competitive_advantage_report.md").is_file()
    assert (OUT / "analysis" / "roadmap_recommendations.md").is_file()
    assert (OUT / "validation" / "acceptance_traceability.json").is_file()
    assert (OUT / "validation" / "continuation_contract.json").is_file()
    assert (OUT / "rca" / "graphify").is_dir()
    assert (OUT / "rca" / "oasdiff").is_dir()
    assert (OUT / "runs" / "exploratory").is_dir()
    assert (OUT / "history" / "previous_runs").is_dir()


def test_competitor_material_has_one_canonical_home() -> None:
    assert (COMP / "EVIDENCE.md").is_file()
    assert (COMP / "COMPETITIVE_INTELLIGENCE_REPORT.md").is_file()
    assert (COMP / "capability_taxonomy.json").is_file()
    assert (COMP / "feature_matrix.json").is_file()
    assert (COMP / "business_objective_matrix.json").is_file()
    assert (COMP / "market_entry_recommendations.json").is_file()
    leftover = SPIKE_DELIV / "733" / "competitors"
    assert not leftover.exists()


def test_no_extra_deliverable_directories_under_spike() -> None:
    names = {path.name for path in SPIKE_DELIV.iterdir()}
    assert names == {"733"}


def test_readme_is_the_directory_contract() -> None:
    readme = (OUT / "README.md").read_text(encoding="utf-8")
    assert "comparative_dashboard.html" in readme
    assert "results/current_results_manifest.json" in readme
    assert "history/previous_runs/" in readme
    assert "generate_733_report.py" in readme


def test_history_manifest_registers_previous_runs() -> None:
    previous = OUT / "history" / "previous_runs"
    assert previous.is_dir()
    assert (previous / "2026-12-22-post-recovery-baseline").is_dir()
    assert (previous / "phase1").is_dir()
    assert (previous / PROTECTED_734_RUN).is_dir()
    index = json.loads((previous / "index.json").read_text(encoding="utf-8"))
    assert index.get("runs"), "previous_runs/index.json has no registered runs"


def test_generated_json_does_not_expose_private_corpus_bodies() -> None:
    for path in OUT.rglob("*.json"):
        rel = str(path.relative_to(OUT))
        if rel.startswith("history/"):
            continue
        text = path.read_text(encoding="utf-8")
        assert "KERNECTOR_EVAL_PRIVATE_DATASET_ROOT=" not in text
        assert "/Users/" not in text
        payload = json.loads(text)
        blob = json.dumps(payload)
        assert "raw ticket" not in blob.lower() or "private" in blob.lower()
        assert payload is not None
