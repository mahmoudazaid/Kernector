"""t76u Graphify native-workflow evaluation seams."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from poc.graphify_native_workflow import (
    GV_IDS,
    assert_gv_identifiers_are_distinct,
    compact_native_question,
    entity_aware_query,
    expand_against_vocabulary,
    graph_edges,
    parse_terse_stdout,
    query_strategy_record,
    relationship_exists,
)

REPO = Path(__file__).resolve().parents[3]
SHOPNOVA_GRAPH = (
    REPO
    / "data"
    / "eval"
    / "spikes"
    / "734"
    / ".run"
    / "graphify"
    / "shopnova_source"
    / "graphify-out"
    / "graph.json"
)
CODEONLY_GRAPH = (
    REPO
    / "data"
    / "eval"
    / "spikes"
    / "734"
    / ".run"
    / "graphify"
    / "t76u_shopnova_codeonly"
    / "graphify-out"
    / "graph.json"
)
SCRIPTS = REPO / "data" / "eval" / "spikes" / "734" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from run_t76u_graphify_validation import (  # noqa: E402
    build_investigation_summary,
    construction_coverage_report,
)


def test_gv_identifiers_do_not_reuse_historical_variants() -> None:
    assert_gv_identifiers_are_distinct()
    assert GV_IDS == ("GV1", "GV2", "GV3", "GV4", "GV5", "GV6", "GV7", "GV8", "GV9")


def test_graph_edges_reads_links_when_edges_are_absent() -> None:
    payload = {
        "nodes": [{"id": "a"}, {"id": "b"}],
        "links": [{"source": "a", "target": "b", "relation": "calls"}],
    }
    edges = graph_edges(payload)
    assert len(edges) == 1
    assert edges[0]["relation"] == "calls"


def test_compact_native_question_uses_ticket_title() -> None:
    ticket = {
        "source_id": "SHN-TEST",
        "title": "Stock Reservation Entry Monitoring List",
        "content": "raw description must not become the native question",
    }
    assert compact_native_question(ticket) == "Stock Reservation Entry Monitoring List"


def test_entity_aware_query_keeps_graph_identifiers() -> None:
    ticket = {
        "title": "Monitoring List",
        "content": "Show reservation_counters on the list.",
    }
    vocabulary = {
        "labels": {"reservation_counters()"},
        "identifiers": {"reservation_counters", "monitoring"},
        "files": {"sre_list.js"},
    }
    query = entity_aware_query(ticket, vocabulary)
    assert "reservation_counters" in query
    record = query_strategy_record("entity_aware", query)
    assert "query" not in record
    assert record["query_token_count"] >= 1
    assert "Show reservation_counters" not in str(record)


def test_expand_against_vocabulary_drops_unmatched_ticket_words() -> None:
    ticket = {"title": "Warehouse Coverage Notes", "content": "reservation_counters"}
    vocabulary = {
        "labels": set(),
        "identifiers": {"reservation_counters"},
        "files": set(),
    }
    assert expand_against_vocabulary(ticket, vocabulary) == ["reservation_counters"]


def test_parse_terse_stdout_reads_file_line() -> None:
    hits = parse_terse_stdout(
        "shopnova/api.py:9  def reservation_counters():\n",
        graph_path=Path("/tmp/shopnova_source/graphify-out/graph.json"),
        command="graphify def <redacted>",
        origin="def",
    )
    assert len(hits) == 1
    assert hits[0].source_file == "shopnova/api.py"
    assert hits[0].location == "L9"


@pytest.mark.skipif(not SHOPNOVA_GRAPH.is_file(), reason="ShopNova graph missing")
def test_shopnova_graph_has_direct_js_calls_and_missing_js_python_edge() -> None:
    import json

    payload = json.loads(SHOPNOVA_GRAPH.read_text(encoding="utf-8"))
    assert relationship_exists(
        payload,
        source_file="shopnova/public/js/sre_list.js",
        target_file="shopnova/public/js/sre_list.js",
        source_label="sre_list.js",
        target_label="inject_counter_bar()",
        relations=("calls",),
    )
    assert not relationship_exists(
        payload,
        source_file="shopnova/public/js/sre_list.js",
        target_file="shopnova/api.py",
    )


@pytest.mark.skipif(not CODEONLY_GRAPH.is_file(), reason="code-only rebuild missing")
def test_code_only_rebuild_uses_links_and_still_misses_js_python_edge() -> None:
    import json

    payload = json.loads(CODEONLY_GRAPH.read_text(encoding="utf-8"))
    assert payload.get("links")
    assert graph_edges(payload)
    assert not relationship_exists(
        payload,
        source_file="shopnova/public/js/sre_list.js",
        target_file="shopnova/api.py",
    )


def test_construction_coverage_excludes_node_only_scenarios() -> None:
    construction = {
        "relationship_coverage": 0.5385,
        "scenarios": [
            {"id": "direct_js_call", "relationship_exists": True},
            {"id": "js_to_python_api", "relationship_exists": False},
            {"id": "hooks_module", "relationship_exists": True},
            {"id": "framework_form_registration", "relationship_exists": True},
        ],
    }
    coverage = construction_coverage_report(construction)
    assert coverage["required_edge_present"] == 1
    assert coverage["required_edge_total"] == 2
    assert coverage["required_edge_coverage"] == 0.5
    assert coverage["reported_relationship_coverage"] == 0.5385


def test_classify_keeps_defer_when_native_and_entity_aware_underperform() -> None:
    construction = {
        "relationship_coverage": 0.5385,
        "shopnova_hooks_degree": 0,
        "scenarios": [
            {
                "id": "js_to_python_api",
                "relationship_exists": False,
                "citation_validation_accepts_code_dependency": False,
                "kernector_retrieval": False,
            },
            {
                "id": "direct_js_call",
                "relationship_exists": True,
                "code_only_relationship_exists": False,
                "citation_validation_accepts_code_dependency": False,
                "kernector_retrieval": True,
            },
            {
                "id": "frappe_document_class",
                "relationship_exists": True,
                "native_affected_hit_count": 2546,
                "citation_validation_accepts_code_dependency": False,
                "kernector_retrieval": True,
            },
            {"id": "hooks_module", "relationship_exists": True},
        ],
    }
    experiments = {
        "GV1": {
            "held_out_retrieval": {
                "f1": 0.0494,
                "precision": 0.0259,
                "mean_hit_count": 176.5,
            }
        },
        "GV2": {
            "held_out_retrieval": {
                "f1": 0.0304,
                "precision": 0.016,
                "mean_hit_count": 152.6,
            }
        },
        "GV3": {
            "held_out_retrieval": {
                "f1": 0.0812,
                "precision": 0.043,
                "false_positive": 557,
                "mean_hit_count": 113.333,
            },
            "held_out_selected": {"f1": 0.1773},
            "held_out_shopnova_only_retrieval": {"f1": 0.2994},
        },
        "GV4": {"held_out_retrieval": {"f1": 0.0302, "precision": 0.0159}},
        "GV5": {"held_out_retrieval": {"f1": 0.0658, "precision": 0.0383}},
        "GV6": {
            "held_out_retrieval": {"f1": 0.127, "precision": 0.087},
            "held_out_shopnova_only_retrieval": {"f1": 0.127},
        },
        "GV7": {"status": "BLOCKED", "reason": "OPENROUTER_API_KEY is unset"},
        "GV8": {"status": "BLOCKED", "reason": "OPENROUTER_API_KEY is unset"},
        "GV9": {"held_out_retrieval": {"f1": 0.0279, "precision": 0.0144}},
        "llm_rerun": {"status": "BLOCKED", "reason": "OPENROUTER_API_KEY is unset"},
    }
    summary, root_causes, methodology, proposal = build_investigation_summary(
        capability={"rows": [{"capability": "query"}]},
        construction=construction,
        experiments=experiments,
        generated_at="2026-12-23T16:00:00Z",
    )
    classes = {item["class"] for item in summary["confirmed_failures"]}
    assert summary["graphify_decision"] == "DEFER"
    assert summary["acceptance_status"] == "INCONCLUSIVE"
    assert summary["entity_aware_outperforms_kernector"] is False
    assert summary["native_outperforms_kernector"] is False
    assert "QUERY_CONSTRUCTION_DEFECT" not in classes
    assert "GRAPH_CONSTRUCTION_GAP" in classes
    assert "EVIDENCE_MAPPING_DEFECT" in classes
    assert "ENVIRONMENT_BLOCKER" in classes
    unconfirmed = {item["class"] for item in summary["unconfirmed_hypotheses"]}
    assert "QUERY_CONSTRUCTION_DEFECT" in unconfirmed
    assert methodology["level_3_downstream_impact"]["status"] == "BLOCKED"
    assert proposal["issue"] == 731
    assert root_causes["acceptance_grade"] is False
    assert summary["citation_validation_weakened"] is False

