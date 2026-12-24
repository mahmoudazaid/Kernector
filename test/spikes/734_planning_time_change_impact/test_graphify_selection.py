"""Bounded Graphify evidence selection and NODE/affected parsing."""

from __future__ import annotations

from pathlib import Path

from poc.graphify_cli import (
    GraphifyHit,
    GraphifyRetrieval,
    format_graphify_evidence,
    parse_graphify_stdout,
    select_graphify_evidence,
)


def test_parse_node_line_captures_src_and_loc() -> None:
    stdout = (
        "NODE SNOrderFulfillment "
        "[src=shopnova/doctype/sn_order_fulfillment.py loc=L4 community=]\n"
        "NODE Document [src= loc= community=]\n"
    )
    hits = parse_graphify_stdout(
        stdout,
        graph_path=Path("/tmp/shopnova_source/graphify-out/graph.json"),
        command="query",
        origin="query",
    )
    assert len(hits) == 2
    assert hits[0].label == "SNOrderFulfillment"
    assert hits[0].source_file.endswith("sn_order_fulfillment.py")
    assert hits[0].location == "L4"
    assert hits[0].repo_id == "shopnova_source"
    assert hits[1].source_file == ""


def test_parse_affected_lines() -> None:
    stdout = (
        "Affected nodes for Foo\n"
        "- Bar [calls] apps/shopnova/foo.py:L10\n"
        "- Baz [inherits] apps/shopnova/baz.py:L2\n"
    )
    hits = parse_graphify_stdout(
        stdout,
        graph_path=Path("/tmp/erpnext_source/graphify-out/graph.json"),
        command="affected",
        origin="affected",
    )
    assert len(hits) == 2
    assert hits[0].label == "Bar"
    assert hits[0].relation == "calls"
    assert hits[0].source_file.endswith("foo.py")
    assert hits[0].location == "L10"
    assert hits[0].repo_id == "erpnext_source"


def test_select_graphify_evidence_respects_char_budget_and_ranks() -> None:
    hits = []
    for i in range(20):
        hits.append(
            GraphifyHit(
                label=f"OrderService{i}" if i < 3 else f"Unrelated{i}",
                source_file=f"shopnova/order_{i}.py" if i < 3 else f"other/{i}.py",
                location=f"L{i}",
                graph_path="/tmp/shopnova_source/graphify-out/graph.json",
                command="query",
                repo_id="shopnova_source",
                origin="query" if i < 5 else "affected",
                relation="calls" if i >= 5 else "",
                is_seed=i < 3,
                bfs_index=i,
            )
        )
    retrieval = GraphifyRetrieval(
        query="order fulfillment",
        hits=tuple(hits),
        raw_outputs=(),
        commands=(),
        elapsed_ms=1.0,
    )
    selection = select_graphify_evidence(
        retrieval,
        max_chars=800,
        max_hits=8,
        per_repo_cap=8,
    )
    assert selection.selected
    assert len(selection.selected) <= 8
    text = format_graphify_evidence(selection)
    assert len(text) <= 800
    assert "OrderService0" in text
    assert selection.dropped
    assert all(hit.repo_id for hit, _rank, _score in selection.selected)
