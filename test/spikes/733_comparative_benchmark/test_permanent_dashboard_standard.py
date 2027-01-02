"""Permanent #733 12-tab dashboard reporting contract."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import generate_to

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
COMP = REPO / "data" / "eval" / "spikes" / "734" / "competitors"
SPIKE_DELIV = REPO / "data" / "eval" / "spikes" / "734" / "deliverables"
HTML_NAME = "comparative_dashboard.html"

TABS = (
    "exec",
    "objectives",
    "datasets",
    "configs",
    "graphify",
    "oasdiff",
    "competitors",
    "objvs",
    "diff",
    "arch",
    "roadmap",
    "accept",
)
TAB_LABELS = (
    "1. Executive Summary",
    "2. Kernector Product Objectives",
    "3. Dataset Coverage",
    "4. Architecture Configurations",
    "5. Graphify Evaluation",
    "6. oasdiff Evaluation",
    "7. Competitor Matrix",
    "8. Business Objectives vs Competitors",
    "9. Competitive Differentiation",
    "10. Architecture Decisions",
    "11. Roadmap Recommendations",
    "12. Evidence and Acceptance Status",
)
CONFIG_IDS = ("A", "B", "C", "D", "E", "F", "G", "G+oasdiff", "H1", "H2")
COMPETITOR_IDS = tuple(f"F{i}" for i in range(1, 15))
ALLOWED_COMPETITOR_STATUSES = {
    "VERIFIED_SUPPORTED",
    "VERIFIED_PARTIAL",
    "VERIFIED_UNSUPPORTED",
    "UNKNOWN",
    "NOT_APPLICABLE",
}


def _html() -> str:
    return (OUT / HTML_NAME).read_text(encoding="utf-8")


def test_dashboard_has_twelve_permanent_tabs_and_fragment_navigation() -> None:
    html = _html()
    for tab, label in zip(TABS, TAB_LABELS, strict=True):
        assert f'id="{tab}"' in html
        assert f'href="#{tab}"' in html
        assert label in html
    assert "const DATA =" not in html


def test_registered_configurations_and_competitors_appear() -> None:
    html = _html()
    for config_id in CONFIG_IDS:
        assert config_id in html
    matrix = json.loads((COMP / "feature_matrix.json").read_text(encoding="utf-8"))
    for competitor_id in COMPETITOR_IDS:
        assert competitor_id in html
        assert competitor_id in matrix["competitors"]


def test_complete_competitor_feature_matrix_is_preserved() -> None:
    html = _html()
    matrix = json.loads((COMP / "feature_matrix.json").read_text(encoding="utf-8"))
    unknown_kept = False
    for competitor_id in COMPETITOR_IDS:
        capabilities = matrix["competitors"][competitor_id]["capabilities"]
        for cell in capabilities.values():
            status = cell.get("status")
            assert status in ALLOWED_COMPETITOR_STATUSES
            if status == "UNKNOWN":
                unknown_kept = True
    assert unknown_kept
    assert "UNKNOWN" in html
    assert "F14" in html


def test_dataset_filtering_tags_and_restricted_notice() -> None:
    html = _html()
    assert 'data-ds="shopnova"' in html or 'data-ds="all"' in html
    assert "Private Jira corpus" in html
    assert "is_private=true" in html
    assert "item_count allowlisted" in html


def test_run_history_is_preserved_and_registered() -> None:
    previous = OUT / "history" / "previous_runs"
    assert (previous / "2026-12-22-post-recovery-baseline").is_dir()
    assert (previous / "phase1").is_dir()
    historical = previous / "2026-12-22-post-recovery-baseline" / "executive_summary.md"
    assert "4/82" in historical.read_text(encoding="utf-8")
    current = json.loads(
        (OUT / "results" / "current_results_manifest.json").read_text(encoding="utf-8")
    )
    assert current["canonical_dashboard"] == (
        "data/eval/spikes/734/deliverables/733/comparative_dashboard.html"
    )
    assert current["tabs"] == list(TABS)


def test_metrics_match_source_artifacts_and_missing_values_are_not_zero() -> None:
    html = _html()
    stats = json.loads(
        (OUT / "results" / "statistical_analysis.json").read_text(encoding="utf-8")
    )
    assert stats["f1"] is None
    assert stats["status"] == "INCONCLUSIVE"
    assert "N/A" in html
    assert "INCONCLUSIVE" in html


def test_static_content_works_without_javascript() -> None:
    html = _html()
    assert "<noscript>" in html
    for tab in TABS:
        assert f'id="{tab}"' in html
    assert "Kernector" in html
    assert "F14" in html


def test_no_duplicate_active_dashboards_or_private_leaks() -> None:
    root_files = {path.name for path in OUT.iterdir() if path.is_file()}
    assert root_files == {
        "README.md",
        "comparative_dashboard.html",
        "native_agent_comparative_dashboard.html",
    }
    assert {path.name for path in SPIKE_DELIV.iterdir()} == {"733"}
    html = _html()
    assert "/Users/" not in html
    assert "data/eval/private/" not in html
    assert "oie-orange-v1" not in html
    readme = (OUT / "README.md").read_text(encoding="utf-8")
    assert "comparative_dashboard.html" in readme
    assert "generate_733_report.py" in readme


def test_incremental_comparisons_and_decision_center() -> None:
    html = _html()
    assert "INCONCLUSIVE" in html
    assert "DEFER" in html
    assert "Ready for owner review" in html
    assert "Technical acceptance achieved" in html


def test_generated_dashboard_matches_committed_twelve_tab_report(tmp_path: Path) -> None:
    dest = generate_to(tmp_path / "733")
    generated = (dest / HTML_NAME).read_text(encoding="utf-8")
    committed = _html()
    assert generated == committed or generated.strip() == committed.strip()
    assert 'id="exec"' in generated
    assert "const DATA =" not in generated
