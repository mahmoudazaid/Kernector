"""Regression tests for configuration and competitor display-label consistency."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "data" / "eval" / "spikes" / "734" / "scripts" / "generate_733_report.py"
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
}

OVERVIEW_FIELDS = (
    "id",
    "display_name",
    "purpose",
    "technologies",
    "how_it_works",
    "difference_from_baseline",
    "capabilities_evaluated",
)

GLOSSARY_TERMS = ("RAG", "Graphify", "oasdiff", "MCP", "API", "F1", "Precision", "Recall")


def _run_generator() -> None:
    proc = subprocess.run(
        [sys.executable, str(GENERATOR)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def _embedded_data(html: str) -> dict:
    match = re.search(r"const DATA = (\{.*?\});\n", html, flags=re.S)
    assert match, "dashboard must embed const DATA"
    return json.loads(match.group(1).replace("<\\/", "</"))


def test_configuration_comparison_uses_canonical_display_names() -> None:
    _run_generator()
    comparison = json.loads(
        (OUT / "results" / "configuration_comparison.json").read_text(encoding="utf-8")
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
    _run_generator()
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    data = _embedded_data(html)
    assert "What Are We Comparing?" in html
    overview_index = html.index("What Are We Comparing?")
    results_index = html.index("Complete configuration comparison")
    assert overview_index < results_index
    overview = {item["id"]: item for item in data["configuration_overview"]}
    assert set(overview) == set(DISPLAY_NAMES)
    for config_id, display_name in DISPLAY_NAMES.items():
        item = overview[config_id]
        for field in OVERVIEW_FIELDS:
            assert item[field]
        assert item["display_name"] == display_name
        assert display_name in html
    f_item = overview["F"]
    for product_name in COMPETITOR_NAMES.values():
        assert product_name in " ".join(f_item["technologies"]) or product_name in html


def test_dashboard_js_renders_descriptive_labels_not_standalone_ids() -> None:
    _run_generator()
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    assert "display_name" in html
    # Labels are server-rendered into HTML (readable with JS disabled).
    assert "Kernector — Baseline RAG" in html
    assert "oasdiff — Standalone API Change Detection" in html
    # Must not fall back to bare configuration-id chart labels.
    assert ".map(c=>[esc(c.id)," not in html
    assert "c.id+' Precision'" not in html
    assert "c.id+' Recall'" not in html
    assert "c.id+' F1'" not in html
    assert "c.id+' cost'" not in html
    assert "c.id+' latency p50'" not in html
    assert "esc(c.id)+' '+esc(c.name)" not in html
    assert 'id="body-sec-config"' in html
    assert "N/A" in html


def test_dashboard_glossary_explains_technical_abbreviations() -> None:
    _run_generator()
    html = (OUT / HTML_NAME).read_text(encoding="utf-8")
    data = _embedded_data(html)
    glossary = {entry["term"]: entry["definition"] for entry in data["glossary"]}
    for term in GLOSSARY_TERMS:
        assert term in glossary
        assert glossary[term]
        assert term in html
    assert data["configuration_comparison"]["configurations"]["A"]["status"] == "exploratory_partial"
    assert data["configuration_comparison"]["configurations"]["D"]["blocker"]
    assert data["statistical_analysis"]["precision"] is None
    assert data["statistical_analysis"]["thresholds_relaxed"] is False
