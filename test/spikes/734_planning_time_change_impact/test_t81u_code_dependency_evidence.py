"""t81u evaluation-only typed code-dependency evidence."""

from __future__ import annotations

from contracts.cases import ALLOWED_IMPACT_KINDS
from poc.code_dependency_evidence import (
    EVAL_CODE_DEPENDENCY_KIND,
    graphify_hit_to_code_dependency,
    records_from_hits,
    validate_code_dependency_evidence,
    validate_jira_requirement_evidence,
    validate_test_case_evidence,
)


def test_typed_code_dependency_includes_required_fields() -> None:
    record = graphify_hit_to_code_dependency(
        repository="shopnova",
        revision="e582e48",
        file="shopnova/hooks.py",
        symbol="hooks.py",
        relationship="registers",
        location="L1",
        provenance="graphify query",
        source_file="shopnova/hooks.py",
        target_file="shopnova/public/js/sre_list.js",
        source_symbol="doctype_js",
        target_symbol="sre_list.js",
        graph_path="shopnova_source/graph.json",
        supporting_references=("shopnova/hooks.py:L1",),
        direction="forward",
    ).as_record()
    assert record["kind"] == EVAL_CODE_DEPENDENCY_KIND
    assert record["file"] == "shopnova/hooks.py"
    assert record["repository"] == "shopnova"
    assert record["revision"] == "e582e48"
    assert record["source_file"] == "shopnova/hooks.py"
    assert record["target_file"] == "shopnova/public/js/sre_list.js"
    assert record["source_symbol"] == "doctype_js"
    assert record["target_symbol"] == "sre_list.js"
    assert record["relationship"] == "registers"
    assert record["direction"] == "forward"
    assert record["graph_path"] == "shopnova_source/graph.json"
    assert record["provenance"] == "graphify query"
    assert record["supporting_references"] == ["shopnova/hooks.py:L1"]
    assert validate_code_dependency_evidence(record)["ok"] is True


def test_code_dependency_is_validated_independently_of_jira_and_tests() -> None:
    record = graphify_hit_to_code_dependency(
        repository="shopnova",
        revision="e582e48",
        file="shopnova/api.py",
        symbol="reservation_counters",
        relationship="contains",
        location="L12",
        provenance="graphify def",
        graph_path="shopnova_source/graph.json",
    ).as_record()
    assert validate_code_dependency_evidence(record)["ok"] is True
    assert validate_jira_requirement_evidence(record)["ok"] is False
    assert validate_test_case_evidence(record)["ok"] is False
    jira = {"kind": "requirement", "target_id": "SHN-187"}
    test_case = {"kind": "test_case", "target_id": "TC-1"}
    assert validate_jira_requirement_evidence(jira)["ok"] is True
    assert validate_test_case_evidence(test_case)["ok"] is True
    assert validate_code_dependency_evidence(jira)["ok"] is False


def test_records_from_hits_populate_graph_path_and_target_symbol() -> None:
    records = records_from_hits(
        [
            {
                "repo_id": "shopnova_source",
                "source_file": "shopnova/public/js/sre_list.js",
                "label": "inject_counter_bar",
                "location": "L40",
                "origin": "query",
                "relation": "calls",
                "command": "graphify query",
                "graph_path": "shopnova_source/graph.json",
                "target_file": "shopnova/public/js/sre_list.js",
                "target_symbol": "inject_counter_bar",
            }
        ],
        revisions={"shopnova_source": "e582e48"},
    )
    assert len(records) == 1
    record = records[0]
    assert record["graph_path"] == "shopnova_source/graph.json"
    assert record["target_symbol"] == "inject_counter_bar"
    assert record["revision"] == "e582e48"
    assert validate_code_dependency_evidence(record)["ok"] is True


def test_records_from_hits_use_origin_when_command_is_missing() -> None:
    records = records_from_hits(
        [
            {
                "repo_id": "shopnova_source",
                "source_file": "shopnova/hooks.py",
                "label": "hooks.py",
                "origin": "outline",
                "graph_path": "shopnova_source",
            }
        ],
        revisions={"shopnova_source": "e582e48"},
    )
    assert len(records) == 1
    assert records[0]["provenance"] == "outline"
    assert validate_code_dependency_evidence(records[0])["ok"] is True


def test_code_dependency_stays_outside_production_impact_kinds() -> None:
    assert EVAL_CODE_DEPENDENCY_KIND not in ALLOWED_IMPACT_KINDS
    incomplete = {"kind": "code_dependency", "file": "shopnova/hooks.py"}
    result = validate_code_dependency_evidence(incomplete)
    assert result["ok"] is False
    assert "graph_path missing" in result["errors"]
