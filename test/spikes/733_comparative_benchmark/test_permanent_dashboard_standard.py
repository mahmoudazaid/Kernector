"""Permanent #733 eight-tab dashboard reporting contract."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
GENERATOR = REPO / "data" / "eval" / "spikes" / "734" / "scripts" / "generate_733_report.py"
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
COMP = REPO / "data" / "eval" / "spikes" / "734" / "competitors"
SPIKE_DELIV = REPO / "data" / "eval" / "spikes" / "734" / "deliverables"
HTML_NAME = "comparative_dashboard.html"

TABS = (
    "overview",
    "configurations",
    "graphify",
    "oasdiff",
    "competitors",
    "datasets",
    "history",
    "decision",
)
TAB_LABELS = (
    "Overview",
    "Configurations",
    "Graphify",
    "oasdiff",
    "Competitors",
    "Datasets",
    "History",
    "Decision",
)
CONFIG_IDS = ("A", "B", "C", "D", "E", "F", "G", "G+oasdiff", "H1", "H2")
CONFIG_NAMES = {
    "A": "Kernector — Baseline RAG",
    "B": "Kernector — Graphify-Assisted RAG",
    "C": "Kernector — Graphify-Primary Retrieval",
    "D": "oasdiff — Standalone API Change Detection",
    "E": "Kernector — oasdiff + AI + Cross-Source Evidence",
    "F": "External Competitor Solutions",
    "G": "External Toolchain — Graphify + Claude Code + Jira MCP",
    "G+oasdiff": "External Toolchain + oasdiff",
    "H1": "Kernector — RAG + Graphify + oasdiff",
    "H2": "Kernector — Graphify-primary + oasdiff",
}
COMPETITOR_IDS = tuple(f"F{i}" for i in range(1, 14))
CAPABILITY_COUNT = 23
COMPARISON_PAIRS = (
    "A vs B",
    "A vs C",
    "B vs C",
    "A vs E",
    "D vs E",
    "B vs H1",
    "E vs H1",
    "C vs H2",
    "H1 vs H2",
    "H1 vs G+oasdiff",
)
DECISIONS = (
    "ADOPT",
    "RETAIN",
    "IMPROVE",
    "INTEGRATE",
    "REPLACE",
    "DEFER",
    "REJECT",
    "REASSESS",
    "INCONCLUSIVE",
)
ALLOWED_COMPETITOR_STATUSES = {
    "VERIFIED_SUPPORTED",
    "VERIFIED_PARTIAL",
    "VERIFIED_UNSUPPORTED",
    "UNKNOWN",
    "NOT_APPLICABLE",
}


def _run_generator() -> None:
    proc = subprocess.run(
        [sys.executable, str(GENERATOR)],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def _html() -> str:
    return (OUT / HTML_NAME).read_text(encoding="utf-8")


def _embedded_data(html: str) -> dict:
    match = re.search(r"const DATA = (\{.*?\});\n", html, flags=re.S)
    assert match, "dashboard must embed const DATA"
    return json.loads(match.group(1).replace("<\\/", "</"))


def test_dashboard_has_eight_permanent_tabs_and_fragment_navigation() -> None:
    _run_generator()
    html = _html()
    for tab, label in zip(TABS, TAB_LABELS, strict=True):
        assert f'id="{tab}"' in html
        assert f'href="#{tab}"' in html
        assert label in html
    assert 'id="prev-tab"' in html
    assert 'id="next-tab"' in html
    assert 'id="dataset-selector"' in html
    assert 'id="run-selector"' in html
    data = _embedded_data(html)
    assert data["tabs"] == list(TABS)


def test_registered_configurations_and_competitors_appear() -> None:
    _run_generator()
    html = _html()
    data = _embedded_data(html)
    for config_id in CONFIG_IDS:
        assert config_id in html
        assert CONFIG_NAMES[config_id] in html
        assert config_id in data["configuration_comparison"]["configurations"]
    matrix = json.loads((COMP / "feature_matrix.json").read_text(encoding="utf-8"))
    for competitor_id in COMPETITOR_IDS:
        assert competitor_id in html
        assert matrix["competitors"][competitor_id]["name"] in html


def test_complete_competitor_feature_matrix_is_preserved() -> None:
    _run_generator()
    html = _html()
    data = _embedded_data(html)
    heatmap = data["heatmap"]
    assert len(heatmap["capabilities"]) == CAPABILITY_COUNT
    names = [row["id"] for row in heatmap["competitors"]]
    assert "Kernector" in names or any(row.get("id") == "Kernector" for row in heatmap["competitors"])
    for competitor_id in COMPETITOR_IDS:
        assert competitor_id in names
    unknown_kept = False
    for row in heatmap["competitors"]:
        if row.get("id") == "Kernector":
            continue
        for cell in (row.get("cells") or {}).values():
            status = cell.get("status")
            assert status in ALLOWED_COMPETITOR_STATUSES
            if status == "UNKNOWN":
                unknown_kept = True
                assert status != "VERIFIED_UNSUPPORTED"
    assert unknown_kept
    assert "VERIFIED_UNSUPPORTED" in html
    assert "UNKNOWN" in html
    assert html.count("planning_time_change_impact") >= 1 or "planning time change impact" in html


def test_dataset_filtering_tags_and_restricted_notice() -> None:
    _run_generator()
    html = _html()
    data = _embedded_data(html)
    dataset_ids = {item["id"] for item in data["datasets"]}
    for required in (
        "shopnova",
        "private_corpus",
        "real_private_apis",
        "public_openapi",
        "graphify_dependency",
    ):
        assert required in dataset_ids
    assert 'data-dataset="shopnova"' in html
    assert 'data-dataset="all"' in html
    assert "Restricted-data notice" in html
    shopnova = next(item for item in data["datasets"] if item["id"] == "shopnova")
    assert shopnova["dataset_hash"]
    assert shopnova["acceptance_eligibility"] in {"INCONCLUSIVE", "blocked", "not_eligible"}


def test_run_history_is_preserved_and_registered() -> None:
    _run_generator()
    html = _html()
    data = _embedded_data(html)
    previous = OUT / "history" / "previous_runs"
    assert (previous / "2026-12-22-post-recovery-baseline").is_dir()
    assert (previous / "phase1").is_dir()
    historical = previous / "2026-12-22-post-recovery-baseline" / "executive_summary.md"
    assert "4/82" in historical.read_text(encoding="utf-8")
    assert data["header"]["run_id"]
    assert data["header"]["timestamp"]
    assert data["header"]["commit_sha"]
    run_ids = {item["run_id"] for item in data["history"]["runs"]}
    assert data["header"]["run_id"] in run_ids
    assert len(run_ids) >= 2
    current = json.loads((OUT / "results" / "current_results_manifest.json").read_text(encoding="utf-8"))
    assert current["canonical_dashboard"] == (
        "data/eval/spikes/734/deliverables/733/comparative_dashboard.html"
    )
    assert current["run_id"] == data["header"]["run_id"]


def test_metrics_match_source_artifacts_and_missing_values_are_not_zero() -> None:
    _run_generator()
    html = _html()
    data = _embedded_data(html)
    a_run = json.loads((OUT / "runs" / "exploratory" / "A.json").read_text(encoding="utf-8"))
    d_run = json.loads((OUT / "runs" / "exploratory" / "D.json").read_text(encoding="utf-8"))
    summary = data["configuration_comparison"]["configurations"]
    assert summary["A"]["precision"] is None
    assert summary["B"]["f1"] is None
    assert "N/A" in html
    assert f"{a_run['claim_citation_valid']}/{a_run['claim_citation_total']}" in html or (
        f"{a_run['summary']['claim_citation_valid']}/{a_run['summary']['claim_citation_total']}" in html
    )
    assert str(d_run.get("latency_p50_ms")) in html or d_run.get("latency_p50_ms") is None
    assert "Citation validity is not impact-detection accuracy" in html
    kpis = data["kpis"]
    assert kpis["best_impact_detection_f1"] is None
    assert kpis["acceptance_eligible_cases"] == 0
    assert data["statistical_analysis"]["f1"] is None


def test_static_content_works_without_javascript() -> None:
    _run_generator()
    html = _html()
    assert "Static HTML (readable with JavaScript disabled)" in html
    for tab in TABS:
        assert f'id="{tab}"' in html
    assert "Kernector — Baseline RAG" in html
    assert "Competitor capability heatmap" in html or "Full feature matrix" in html
    assert re.search(r'<div id="body-sec-[^"]+"></div>', html) is None
    # JS-off default: pages stay visible until html.js hides inactive tabs.
    assert "html.js .page" in html or ".page{display:block" in html.replace(" ", "")


def test_no_duplicate_active_dashboards_or_private_leaks() -> None:
    _run_generator()
    root_files = {path.name for path in OUT.iterdir() if path.is_file()}
    assert root_files == {"README.md", "comparative_dashboard.html"}
    assert {path.name for path in SPIKE_DELIV.iterdir()} == {"733"}
    assert not (OUT / "shopnova_benchmark_dashboard.html").exists()
    html = _html()
    assert "/Users/" not in html
    assert "data/eval/private/" not in html
    assert "oie-orange-v1" not in html
    readme = (OUT / "README.md").read_text(encoding="utf-8")
    assert "comparative_dashboard.html" in readme
    assert "generate_733_report.py" in readme


def test_incremental_comparisons_and_decision_center() -> None:
    _run_generator()
    html = _html()
    data = _embedded_data(html)
    for pair in COMPARISON_PAIRS:
        assert pair in html
    decisions = data["decisions"]
    for key in ("existing_rag", "graphify", "oasdiff", "combined", "deterministic", "external_toolchain"):
        assert key in decisions
        assert decisions[key]["decision"] in DECISIONS
    assert decisions["graphify"]["decision"] != "ADOPT"
    assert data["header"]["overall_status"] == "INCONCLUSIVE"
    assert "Architecture decision: IMPROVE." in html
    assert "Architecture decision: REASSESS." in html
    assert "Do not automatically recommend adoption" in html or "acceptance evidence is unavailable" in html.lower()


def test_t76u_native_workflow_investigation_is_on_canonical_dashboard() -> None:
    _run_generator()
    html = _html()
    data = _embedded_data(html)
    investigation = data["graphify_native_investigation"]
    assert investigation["investigation_completed"] is True
    assert investigation["graphify_decision"] == "DEFER"
    assert investigation["acceptance_status"] == "INCONCLUSIVE"
    assert investigation["native_outperforms_kernector"] is False
    assert investigation["using_graphify_correctly"] is False
    assert investigation["citation_validation_weakened"] is False
    assert investigation["production_graphify_implemented"] is False
    assert investigation["construction_coverage"]["required_edge_coverage"] == 0.4545
    assert investigation["held_out_retrieval_f1"]["GV3"] == 0.0812
    assert investigation["held_out_retrieval_f1"]["GV1"] == 0.0494
    ids = {row["id"] for row in data["graphify_experiments"]}
    assert {"G1", "GV1", "GV3", "GV7", "GV9"} <= ids
    measured = {row["id"]: row for row in data["graphify_experiments"] if row["id"] in {"GV7", "GV8"}}
    assert measured["GV7"]["status"] == "MEASURED"
    assert measured["GV7"]["f1"] == 0.0812
    assert measured["GV8"]["status"] == "MEASURED"
    assert measured["GV8"]["f1"] == 0.0
    assert data["header"]["run_id"].startswith("733-t137u-")
    assert data["decisions"]["graphify"]["decision"] == "DEFER"
    assert "Official Graphify versus Kernector usage" in html
    assert "t76u Graphify native workflow" in html
    assert "t81u remaining Graphify validation" in html
    assert "t103u DeepSeek OpenRouter rerun" in html
    assert "t137u post-merge DeepSeek OpenRouter rerun" in html
    assert "Architecture decision: IMPROVE." in html
    assert "/Users/" not in html
    assert "data/eval/private/" not in html


def test_t81u_remaining_validation_is_on_canonical_dashboard() -> None:
    _run_generator()
    html = _html()
    data = _embedded_data(html)
    validation = data["graphify_t81u_validation"]
    assert validation["run_label"] == "t81u"
    assert validation["acceptance_status"] == "INCONCLUSIVE"
    assert validation["citation_validation_weakened"] is False
    assert validation["production_graphify_implemented"] is False
    assert validation["gv2_was_complete_documented_workflow"] is False
    assert validation["previous_required_edge_coverage"] == 0.4545
    ast = validation.get("ast_coverage") or {}
    semantic = validation.get("semantic_coverage") or {}
    if ast:
        assert ast.get("required_edge_coverage") == 0.4545
    if semantic:
        assert semantic.get("required_edge_coverage") == 0.4545
        assert validation.get("semantic_recovered_required_edges") == []
    if validation.get("graphify_decision"):
        assert validation["graphify_decision"] in DECISIONS
        assert data["header"]["run_id"].startswith("733-t137u-")
    assert "t81u remaining Graphify validation" in html
    assert "Architecture decision: IMPROVE." in html
    assert "/Users/" not in html
    assert "data/eval/private/" not in html


def test_t103u_deepseek_rerun_is_on_canonical_dashboard() -> None:
    _run_generator()
    html = _html()
    data = _embedded_data(html)
    validation = data["graphify_t103u_validation"]
    assert validation["run_label"] == "t103u"
    assert validation["chat_model"] == "deepseek/deepseek-v4.1-flash"
    assert validation["historical_chat_model"] == "openai/gpt-5-mini"
    assert validation["acceptance_status"] == "INCONCLUSIVE"
    assert validation["graphify_decision"] == "DEFER"
    assert validation["oasdiff_decision"] == "IMPROVE"
    assert validation["gv7_status"] == "MEASURED"
    assert validation["gv8_status"] == "MEASURED"
    assert validation["gv2_deepseek_openrouter"] == "NOT_SUPPORTED"
    assert validation["acceptance_grade"] is False
    comparison = validation.get("comparison") or {}
    assert comparison.get("config_c_total_impacts") == 0
    assert comparison.get("config_c_silent_rag_fallback") is False
    a_run = json.loads((OUT / "runs" / "exploratory" / "A.json").read_text(encoding="utf-8"))
    assert a_run.get("chat_model") == "deepseek/deepseek-v4.1-flash"
    gpt5 = OUT / "history" / "previous_runs" / "733-gpt5mini-historical-llm" / "A.json"
    historical = json.loads(gpt5.read_text(encoding="utf-8"))
    assert historical.get("chat_model") == "openai/gpt-5-mini"
    assert data["header"]["run_id"].startswith("733-t137u-")
    assert "t103u DeepSeek OpenRouter rerun" in html
    assert "deepseek/deepseek-v4.1-flash" in html
    assert "Architecture decision: IMPROVE." in html
    assert "Architecture decision: REASSESS." in html
    assert "/Users/" not in html
    assert "data/eval/private/" not in html


def test_t137u_post_merge_rerun_is_on_canonical_dashboard() -> None:
    _run_generator()
    html = _html()
    data = _embedded_data(html)
    validation = data["graphify_t137u_validation"]
    assert validation["run_label"] == "t137u"
    assert validation["chat_model"] == "deepseek/deepseek-v4.1-flash"
    assert validation["historical_chat_model"] == "openai/gpt-5-mini"
    assert validation["embedding_model"] == "qwen/qwen3-embedding-8b"
    assert validation["acceptance_status"] == "INCONCLUSIVE"
    assert validation["graphify_decision"] == "DEFER"
    assert validation["oasdiff_decision"] == "IMPROVE"
    assert validation["rag_decision"] == "RETAIN"
    assert validation["combined_architecture_decision"] == "RETAIN"
    assert validation["gv7_status"] == "MEASURED"
    assert validation["gv8_status"] == "MEASURED"
    assert validation["gv2_deepseek_openrouter"] == "NOT_SUPPORTED"
    assert validation["acceptance_grade"] is False
    comparison = validation.get("comparison") or {}
    assert comparison.get("config_c_total_impacts") == 0
    assert comparison.get("config_c_silent_rag_fallback") is False
    assert comparison.get("config_h2_total_impacts") == 0
    a_run = json.loads((OUT / "runs" / "exploratory" / "A.json").read_text(encoding="utf-8"))
    assert a_run.get("chat_model") == "deepseek/deepseek-v4.1-flash"
    assert data["header"]["run_id"].startswith("733-t137u-")
    assert "t137u post-merge DeepSeek OpenRouter rerun" in html
    assert "qwen/qwen3-embedding-8b" in html
    assert "Architecture decision: IMPROVE." in html
    assert "Architecture decision: REASSESS." in html
    assert "/Users/" not in html
    assert "data/eval/private/" not in html
    competitors_page = html[html.find('id="competitors"') : html.find('id="datasets"')]
    assert "t137u competitor execution status" in competitors_page
    assert "FAILED_EXECUTION" in competitors_page
    assert "BLOCKED_NO_ACCESS" in competitors_page
    assert "bump-cli" in competitors_page
