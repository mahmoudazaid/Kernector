"""#734 competitive dashboard: 15 sections, status legend, no zero-filled metrics."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[3]
_SCRIPTS = _REPO / "data" / "eval" / "spikes" / "734" / "scripts"

EXPECTED_SECTIONS = (
    ("sec-kpi", "Executive KPI Snapshot"),
    ("sec-heatmap", "Competitor Capability Heatmap"),
    ("sec-config", "Configuration Comparison A–G"),
    ("sec-config-a-phases", "Config A Exploratory Phases"),
    ("sec-scenario", "Scenario Matrix"),
    ("sec-positioning", "Competitive Positioning"),
    ("sec-regional", "Regional Presence — Germany, EU and MENA"),
    ("sec-customers", "Named Customers and Adoption Evidence"),
    ("sec-pricing", "Pricing and Total Cost of Ownership"),
    ("sec-advantage", "Competitive Advantage Matrix"),
    ("sec-market-entry", "Market-Entry Opportunities"),
    ("sec-evidence", "Evidence Completeness"),
    ("sec-qa", "Strategic Questions and Answers"),
    ("sec-sources", "Source Inventory"),
    ("sec-roadmap", "Roadmap Recommendations"),
)

STATUS_CLASSES = (
    "MEASURED",
    "EXPLORATORY",
    "DOCUMENTATION_VERIFIED",
    "PARTIAL",
    "UNKNOWN",
    "BLOCKED",
    "NOT_APPLICABLE",
    "VERIFIED_SUPPORTED",
    "VERIFIED_UNSUPPORTED",
    "VERIFIED_PARTIAL",
    "VERIFIED_OFFICE_OR_PARTNER",
)

MATRIX_KEYS = (
    "heatmap",
    "regional",
    "customers",
    "pricing",
    "adoption",
    "market_entry",
    "market_entry_recommendations",
)


@pytest.fixture(scope="module")
def regen():
    spec = importlib.util.spec_from_file_location("regenerate_deliverables_734", _SCRIPTS / "regenerate_deliverables.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def dashboard(regen):
    feature = regen._load_feature()
    registry = regen.build_evidence_registry(feature)
    eligibility = regen.build_eligibility_report()
    blockers = regen.build_execution_blockers()
    benchmarks = regen.build_benchmark_results(blockers)
    data = regen.build_dashboard_data(feature, registry, eligibility, blockers, benchmarks)
    return data, regen.render_dashboard_html(data), (feature, registry, eligibility, blockers, benchmarks)


def _embedded_data(html: str) -> dict:
    match = re.search(r"const DATA = (\{.*?\});\n", html, re.DOTALL)
    assert match, "dashboard must embed `const DATA = ...`"
    return json.loads(match.group(1).replace("<\\/", "</"))


def test_all_15_sections_present(dashboard):
    _, html, _ = dashboard
    for sid, title in EXPECTED_SECTIONS:
        assert f'id="{sid}"' in html, sid
        assert f'href="#{sid}"' in html, f"nav link for {sid}"
        assert title in html, title
    assert html.count('<section class="sec"') == 15


def test_status_legend_classes_present(dashboard):
    _, html, _ = dashboard
    for status in STATUS_CLASSES:
        assert f".st-{status}" in html, f"css for {status}"
        assert f'class="badge st-{status}"' in html, f"legend badge for {status}"


def test_embedded_data_includes_all_matrices(dashboard):
    data, html, _ = dashboard
    embedded = _embedded_data(html)
    assert embedded["kpis"] == data["kpis"]
    for key in MATRIX_KEYS:
        assert key in embedded and embedded[key], key
    assert "exploratory_results" in embedded
    assert embedded["exploratory_results"] == {}
    assert len(embedded["sources"]) > 0
    assert len(embedded["strategic_qa"]) >= 5
    assert embedded["regional"]["regions"][0]["id"] == "germany"


def test_empty_precision_recall_not_rendered_as_zero(dashboard):
    data, html, _ = dashboard
    assert data["precision_recall"]["series"] == []
    embedded = _embedded_data(html)
    assert embedded["precision_recall"]["series"] == []
    # Unmeasured config metrics stay null, never 0.
    for cfg in embedded["configuration_comparison"]:
        assert cfg["measured"] is False
        for metric in ("precision", "recall", "f1", "latency_p95_ms", "cost_per_analysis_usd"):
            assert cfg[metric] is None, (cfg["id"], metric)
    assert embedded["kpis"]["measured_configs"] == 0
    # Chart shell declares zero series and JS falls back to N/A rather than bars.
    assert 'N/A' in html and 'No series drawn' in html
    assert re.search(r'"precision"\s*:\s*0(?:\.0+)?\s*[,}]', json.dumps(embedded)) is None
    assert re.search(r'"(?:recall|f1)"\s*:\s*0(?:\.0+)?\s*[,}]', json.dumps(embedded)) is None


def test_non_numeric_exploratory_series_are_dropped(dashboard, regen):
    _, _, args = dashboard
    data = regen.build_dashboard_data(
        *args,
        exploratory_results={"precision_recall": [{"label": "X", "precision": None, "recall": None, "f1": None}]},
    )
    assert data["precision_recall"]["series"] == []


def test_numeric_exploratory_series_are_kept_as_given(dashboard, regen):
    _, _, args = dashboard
    series = [{"label": "synthetic-test", "precision": 0.5, "recall": None, "n": 3, "evidence_class": "EXPLORATORY"}]
    data = regen.build_dashboard_data(*args, exploratory_results={"precision_recall": series})
    assert data["precision_recall"]["series"] == series


def test_heatmap_filter_controls_exist(dashboard):
    _, html, _ = dashboard
    for control in ("fComp", "fCap", "fStatus", "fEv", "fSearch", "fReset"):
        assert f'id="{control}"' in html, control
    assert 'class="cellbtn' in html
    assert "heatCount" in html


def test_interactive_ui_and_evidence_links(dashboard):
    _, html, _ = dashboard
    assert 'meta name="viewport"' in html
    assert "@media(max-width" in html
    assert 'data-filter=' in html  # per-table filter boxes
    assert "table.sortable th" in html  # sortable tables
    assert 'rel="noopener noreferrer"' in html  # clickable evidence URLs
    assert "function drill(" in html  # drill-down
    assert "<script src=" not in html and "<link " not in html  # standalone, no external assets


def test_unknown_reduction_and_funnel_preserved(dashboard):
    data, html, _ = dashboard
    ur = data["unknown_reduction"]
    assert ur["before"]["pct"] > ur["after"]["pct"]
    assert data["eligibility_funnel"]["eligible_core"] == 0
    assert "UNKNOWN reduction" in html and "eligibility funnel" in html.lower()
    assert data["kpis"]["eligible_core"] == 0
    assert data["kpis"]["hands_on_competitors"] == 0


def test_script_terminator_escaped(regen, dashboard):
    data, _, _ = dashboard
    tainted = {**data, "benchmark_summary": "</script><b>x</b>"}
    html = regen.render_dashboard_html(tainted)
    assert html.count("</script>") == 1
