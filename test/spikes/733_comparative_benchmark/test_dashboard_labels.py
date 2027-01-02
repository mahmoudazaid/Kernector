"""Regression tests for configuration and competitor display-label consistency."""

from __future__ import annotations

import json
from pathlib import Path

from conftest import generate_to

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
HTML_NAME = "comparative_dashboard.html"

DISPLAY_NAMES = {
    "A": "Kernector — Baseline RAG",
    "B": "Kernector — Graphify-Assisted RAG",
    "C": "Kernector — Graphify-Primary Retrieval",
    "D": "oasdiff — Standalone API Change Detection",
    "E": "Kernector — oasdiff + AI + Cross-Source Evidence",
    "H1": "Kernector — RAG + Graphify + oasdiff",
    "H2": "Kernector — Graphify-primary + oasdiff",
    "F": "External Competitor Solutions",
    "G": "External Toolchain — Graphify + Claude Code + Jira MCP",
    "G+oasdiff": "External Toolchain + oasdiff",
}

DASHBOARD_SHORT_LABELS = {
    "A": "A Baseline RAG",
    "B": "B Graphify-assisted RAG",
    "C": "C Graphify-primary",
    "D": "D oasdiff standalone",
    "E": "E oasdiff + AI + cross-source",
    "H1": "H1 RAG + Graphify + oasdiff",
    "H2": "H2 Graphify-primary + oasdiff",
    "F": "F Competitors",
    "G": "G External toolchain",
    "G+oasdiff": "G+oasdiff",
}

COMPETITOR_NAMES = {
    "F1": "Atlassian Jira Planner / Rovo / Teamwork Graph",
    "F2": "Optic",
    "F3": "itemis ANALYZE",
    "F4": "Teamscale",
    "F5": "PactFlow",
    "F6": "Bump.sh",
    "F7": "CodeScene",
    "F8": "Tricentis SeaLights",
    "F9": "Sourcegraph",
    "F10": "Atlas",
    "F11": "CAST Imaging",
    "F12": "Xray AI Hub",
    "F13": "SonarQube",
    "F14": "Graphify Commercial",
}


def test_configuration_comparison_uses_canonical_display_names(tmp_path: Path) -> None:
    dest = generate_to(tmp_path / "733")
    comparison = json.loads(
        (dest / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
    )
    for config_id, display_name in DISPLAY_NAMES.items():
        row = comparison["configurations"][config_id]
        assert row["id"] == config_id
        assert row["display_name"] == display_name
        assert row["precision"] is None
        if config_id not in {"A", "B", "C", "D", "E", "H1", "H2"}:
            assert row["measured"] is False
    for competitor_id, product_name in COMPETITOR_NAMES.items():
        assert comparison["competitor_subconfigs"][competitor_id]["name"] == product_name


def test_dashboard_overview_explains_every_configuration_before_results() -> None:
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    recommendations = (
        OUT / "analysis" / "architecture_recommendations.md"
    ).read_text(encoding="utf-8")
    for config_id, display_name in DISPLAY_NAMES.items():
        assert (
            display_name in html
            or DASHBOARD_SHORT_LABELS[config_id] in html
            or display_name in recommendations
        )
    for product_name in COMPETITOR_NAMES.values():
        assert product_name.split()[0] in html or product_name in html


def test_dashboard_js_renders_descriptive_labels_not_standalone_ids() -> None:
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    assert "Kernector" in html
    assert "oasdiff" in html
    assert ".map(c=>[esc(c.id)," not in html
    assert "c.id+' Precision'" not in html
    assert "N/A" in html


def test_dashboard_glossary_explains_technical_abbreviations() -> None:
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    for term in ("RAG", "Graphify", "oasdiff"):
        assert term in html
    stats = json.loads(
        (OUT / "results" / "statistical_analysis.json").read_text(encoding="utf-8")
    )
    assert stats["precision"] is None
    assert stats["thresholds_relaxed"] is False
