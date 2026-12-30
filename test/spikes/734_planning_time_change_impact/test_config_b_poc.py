"""Config B: Graphify evidence fused with RAG; Graphify failures fail closed."""

from __future__ import annotations

from typing import Any

import pytest

from application.contracts import AskRequest
from contracts.citation_validation import CitationContext, EvidenceIndexEntry
from poc.config_b.runner import ConfigBRunnerError, run_config_b_case
from poc.eval_context import EvalRunContext
from poc.graphify_cli import GraphifyCliError, GraphifyHit, GraphifyRetrieval
from poc.prompts import IMPACT_PROMPT_KEY, impact_prompt_content_hash

_ANSWER = """
{"impacts": [{"kind": "work_item", "target_id": "WI-1", "evidence_refs": ["art-1"]}],
 "abstained_dimensions": [], "unsupported_dimensions": [], "no_impact": false,
 "product_gaps": []}
"""


class _FakeAsk:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: list[Any] = []

    def execute(self, request: Any, settings: Any = None) -> Any:
        self.calls.append((request, settings))

        class _Resp:
            def __init__(self, text: str) -> None:
                self.answer = text
                self.run = {"model": "test-model"}

        return _Resp(self.answer)


def _pins() -> dict[str, Any]:
    return {
        "config": "B",
        "adapter_version": "0.1.0-b",
        "dataset_sha256": "a" * 64,
        "commit_sha": "b" * 40,
        "working_tree_dirty": False,
        "model_id": "test-model",
        "model_version": "1",
        "prompt_content_hashes": {IMPACT_PROMPT_KEY: impact_prompt_content_hash()},
        "decoding": {"temperature": 0.0},
        "retrieval_limit": 8,
        "assemble_token_budget": 4000,
        "case_set_version": "v0-synthetic",
        "gt_freeze_id": None,
        "cluster_key": "epic",
        "ci_method": "cluster_bootstrap",
    }


def _ctx() -> EvalRunContext:
    return EvalRunContext(
        workspace_id="ws",
        project_id="proj",
        caller=object(),
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        case_id="case-b",
        source_id="SYN-1",
        query="impact?",
        pins=_pins(),
        index_root="/tmp/index",
        shopnova_eval_authorized=True,
    )


def _citation_ctx() -> CitationContext:
    entry = EvidenceIndexEntry(
        artifact_id="art-1",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="supports WI-1",
        supports_targets=frozenset({"WI-1"}),
        supports_kinds=frozenset({"work_item"}),
    )
    return CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({"art-1"}),
        index={"art-1": entry},
    )


def _graphify_hit() -> GraphifyRetrieval:
    hit = GraphifyHit(
        label="SNOrderFulfillment",
        source_file="shopnova/doctype/sn_order_fulfillment.py",
        location="L1",
        graph_path="shopnova/graph.json",
        command="graphify query",
    )
    return GraphifyRetrieval(
        query="sales order",
        hits=(hit,),
        raw_outputs=("NODE SNOrderFulfillment [src=shopnova/doctype/sn_order_fulfillment.py loc=L1]",),
        commands=("graphify query sales order",),
        elapsed_ms=12.0,
    )


def test_config_b_keeps_graphify_in_dedicated_budget_lane() -> None:
    assemble_calls: list[Any] = []

    def assemble_fn(request: Any) -> dict[str, str]:
        assemble_calls.append(request)
        return {"bundle": "rag-ok"}

    ask = _FakeAsk(_ANSWER)
    result = run_config_b_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        assemble_fn=assemble_fn,
        list_relationships_fn=lambda *_a, **_k: (),
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
        graph_paths=["shopnova/graph.json"],
        graphify_bin="graphify",
        graphify_query="sales order",
        retrieve_fn=lambda **_k: _graphify_hit(),
    )
    assert assemble_calls
    assert result.prediction["config"] == "B"
    assert "graphify_hit_count=1" in result.prediction["product_gaps"]
    assert result.graphify.hits[0].label == "SNOrderFulfillment"
    query = ask.calls[0][0].query
    assert "SNOrderFulfillment" in query
    assert "rag-ok" in query
    assert "Graphify evidence:" in query
    assert result.query_truncated is False
    assert result.citations_valid is True


def test_build_impact_query_graphify_lane_avoids_assemble_blowup() -> None:
    from poc.impact_reasoner import build_impact_query

    query, truncated = build_impact_query(
        planning_snapshot={"k": "v"},
        assemble_summary="a" * 8000,
        relationship_summary="b" * 2000,
        graphify_summary="GRAPHIFY_HIT_MARKER " + ("g" * 2000),
        max_input_length=12000,
        assemble_budget_share=0.45,
        relationship_budget_share=0.25,
        graphify_budget_share=0.30,
    )
    assert len(query) <= 12000
    assert "GRAPHIFY_HIT_MARKER" in query
    # Assemble may truncate; Graphify lane must still retain the marker.
    assert truncated is True  # assemble exceeds its share
    assert query.index("GRAPHIFY_HIT_MARKER") > query.index("Assemble context:")


def test_config_b_ranks_graphify_into_lane_without_query_truncation() -> None:
    """Many Graphify hits must be relevance-bounded into the lane, not hard-truncated."""
    hits = tuple(
        GraphifyHit(
            label=f"Sym{i}",
            source_file=f"shopnova/f{i}.py",
            location=f"L{i}",
            graph_path="shopnova/graph.json",
            command="graphify query",
            repo_id="shopnova",
            origin="code",
        )
        for i in range(120)
    )
    retrieval = GraphifyRetrieval(
        query="sales order",
        hits=hits,
        raw_outputs=(),
        commands=("graphify query sales order",),
        elapsed_ms=1.0,
    )
    ask = _FakeAsk(_ANSWER)
    result = run_config_b_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        assemble_fn=lambda _req: {"bundle": "a" * 9000},
        list_relationships_fn=lambda *_a, **_k: (),
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
        graph_paths=["shopnova/graph.json"],
        graphify_bin="graphify",
        graphify_query="sales order",
        retrieve_fn=lambda **_k: retrieval,
        max_input_length=10_000,
    )
    gaps = result.prediction["product_gaps"]
    assert result.query_truncated is False
    assert "graphify_evidence_bounded" in gaps
    assert "assemble_bounded_to_budget_share" in gaps
    assert "graphify_lane_truncated" not in gaps
    assert any(g.startswith("graphify_dropped_count=") for g in gaps)
    assert "Sym0" in ask.calls[0][0].query or "Sym" in ask.calls[0][0].query
    query = ask.calls[0][0].query
    assert "Citation support catalog:" in query
    dropped_count = 0
    for gap in gaps:
        if isinstance(gap, str) and gap.startswith("graphify_dropped_count="):
            dropped_count = int(gap.split("=", 1)[1])
    assert dropped_count > 0
    catalog = query.split("Citation support catalog:", 1)[1]
    graphify_block = query.split("Graphify evidence:", 1)[1]
    selected_ids = {
        hit.evidence_id
        for hit in hits
        if f"- {hit.label} src={hit.source_file}" in graphify_block
    }
    dropped_ids = {hit.evidence_id for hit in hits} - selected_ids
    assert selected_ids
    assert dropped_ids
    # Dropped Graphify IDs remain indexed, but they are not visible evidence.
    for evidence_id in dropped_ids:
        assert evidence_id not in catalog
    for evidence_id in selected_ids:
        assert f"{evidence_id} kinds=(none) supports=(none)" in catalog


def test_config_b_keeps_selected_graphify_hits_after_catalog_rebuild() -> None:
    """Selected Graphify hits must remain visible after the catalog is rebuilt."""
    hits = tuple(
        GraphifyHit(
            label=f"Sym{i}",
            source_file=f"shopnova/f{i}.py",
            location=f"L{i}",
            graph_path="shopnova/graph.json",
            command="graphify query",
            repo_id="shopnova",
            origin="code",
        )
        for i in range(40)
    )
    retrieval = GraphifyRetrieval(
        query="sales order",
        hits=hits,
        raw_outputs=(),
        commands=("graphify query sales order",),
        elapsed_ms=1.0,
    )
    ask = _FakeAsk(_ANSWER)
    result = run_config_b_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        assemble_fn=lambda _req: {"source_id": "art-1", "bundle": "a" * 2000},
        list_relationships_fn=lambda *_a, **_k: (),
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
        graph_paths=["shopnova/graph.json"],
        graphify_bin="graphify",
        graphify_query="sales order",
        retrieve_fn=lambda **_k: retrieval,
        max_input_length=5500,
    )
    query = ask.calls[0][0].query
    graphify_block = query.split("Graphify evidence:", 1)[1]
    visible = [
        hit
        for hit in hits
        if f"- {hit.label} src={hit.source_file}" in graphify_block
    ]
    selected_count = 0
    for gap in result.prediction["product_gaps"]:
        if isinstance(gap, str) and gap.startswith("graphify_selected_count="):
            selected_count = int(gap.split("=", 1)[1])
    assert selected_count > 0
    assert len(visible) == selected_count
    assert result.query_truncated is False


def test_config_b_reselects_graphify_after_final_catalog_growth() -> None:
    """Catalog growth after the second selection must not slice the Graphify lane."""
    n_rag = 4
    extra_supports = 22
    index: dict[str, EvidenceIndexEntry] = {}
    assemble_ids: list[str] = []
    for i in range(n_rag):
        artifact_id = f"SHN-{1000 + i}"
        assemble_ids.append(artifact_id)
        supports = {artifact_id}
        for j in range(extra_supports):
            supports.add(f"T{i:02d}{j:02d}XXXX")
        index[artifact_id] = EvidenceIndexEntry(
            artifact_id=artifact_id,
            workspace_id="ws",
            project_id="proj",
            revision_at="2023-01-01T00:00:00Z",
            content="x",
            supports_targets=frozenset(supports),
            supports_kinds=frozenset({"work_item", "requirement", "test"}),
        )
        for support_id in supports:
            if support_id not in index:
                index[support_id] = EvidenceIndexEntry(
                    artifact_id=support_id,
                    workspace_id="ws",
                    project_id="proj",
                    revision_at="2023-01-01T00:00:00Z",
                    content="x",
                    supports_targets=frozenset({support_id}),
                    supports_kinds=frozenset({"work_item"}),
                )
    index["SYN-1"] = EvidenceIndexEntry(
        artifact_id="SYN-1",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="x",
        supports_targets=frozenset({"SYN-1"}),
        supports_kinds=frozenset({"work_item"}),
    )
    citation_context = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-06-01T00:00:00Z",
        authorized_artifact_ids=frozenset(index),
        index=index,
    )
    hits = tuple(
        GraphifyHit(
            label=f"S{i:03d}",
            source_file=f"erpnext/{'p' * 48}/m{i:03d}.py",
            location=f"L{i}",
            graph_path="erpnext/graph.json",
            command="graphify query",
            repo_id="erpnext_source",
            origin="query",
        )
        for i in range(80)
    )
    retrieval = GraphifyRetrieval(
        query="impact",
        hits=hits,
        raw_outputs=(),
        commands=("graphify query",),
        elapsed_ms=1.0,
    )
    ask = _FakeAsk(
        '{"impacts":[],"abstained_dimensions":["requirements"],'
        '"unsupported_dimensions":[],"no_impact":false,"product_gaps":[]}'
    )
    result = run_config_b_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        assemble_fn=lambda _req: {
            "source_id": "SYN-1",
            "items": [{"source_id": artifact_id} for artifact_id in assemble_ids],
            "bundle": (" ".join(["SYN-1", *assemble_ids]) + " ")
            + ("assemble context word " * 500),
        },
        list_relationships_fn=lambda *_a, **_k: (),
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=citation_context,
        graph_paths=["erpnext/graph.json"],
        graphify_bin="graphify",
        graphify_query="impact",
        retrieve_fn=lambda **_k: retrieval,
        max_input_length=10_000,
    )
    gaps = result.prediction["product_gaps"]
    query = ask.calls[0][0].query
    graphify_block = query.split("Graphify evidence:", 1)[1]
    selected_count = 0
    for gap in gaps:
        if isinstance(gap, str) and gap.startswith("graphify_selected_count="):
            selected_count = int(gap.split("=", 1)[1])
    visible = [
        hit
        for hit in hits
        if f"- {hit.label} src={hit.source_file}" in graphify_block
    ]
    assert result.query_truncated is False
    assert "graphify_lane_truncated" not in gaps
    assert selected_count > 0
    assert len(visible) == selected_count
    assert len(query) <= 10_000


def test_config_b_breaks_catalog_selection_oscillation() -> None:
    """Catalog/select oscillation must shrink Graphify evidence instead of slicing."""
    n_rag = 3
    extra_supports = 22
    index: dict[str, EvidenceIndexEntry] = {}
    assemble_ids: list[str] = []
    for i in range(n_rag):
        artifact_id = f"SHN-{1000 + i}"
        assemble_ids.append(artifact_id)
        supports = {artifact_id}
        for j in range(extra_supports):
            supports.add(f"T{i:02d}{j:02d}XXXX")
        index[artifact_id] = EvidenceIndexEntry(
            artifact_id=artifact_id,
            workspace_id="ws",
            project_id="proj",
            revision_at="2023-01-01T00:00:00Z",
            content="x",
            supports_targets=frozenset(supports),
            supports_kinds=frozenset({"work_item", "requirement", "test"}),
        )
        for support_id in supports:
            if support_id not in index:
                index[support_id] = EvidenceIndexEntry(
                    artifact_id=support_id,
                    workspace_id="ws",
                    project_id="proj",
                    revision_at="2023-01-01T00:00:00Z",
                    content="x",
                    supports_targets=frozenset({support_id}),
                    supports_kinds=frozenset({"work_item"}),
                )
    index["SYN-1"] = EvidenceIndexEntry(
        artifact_id="SYN-1",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="x",
        supports_targets=frozenset({"SYN-1"}),
        supports_kinds=frozenset({"work_item"}),
    )
    citation_context = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-06-01T00:00:00Z",
        authorized_artifact_ids=frozenset(index),
        index=index,
    )
    hits = tuple(
        GraphifyHit(
            label=f"S{i:03d}",
            source_file=f"erpnext/{'p' * 48}/m{i:03d}.py",
            location=f"L{i}",
            graph_path="erpnext/graph.json",
            command="graphify query",
            repo_id="erpnext_source",
            origin="query",
        )
        for i in range(80)
    )
    retrieval = GraphifyRetrieval(
        query="impact",
        hits=hits,
        raw_outputs=(),
        commands=("graphify query",),
        elapsed_ms=1.0,
    )
    ask = _FakeAsk(
        '{"impacts":[],"abstained_dimensions":["requirements"],'
        '"unsupported_dimensions":[],"no_impact":false,"product_gaps":[]}'
    )
    result = run_config_b_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        assemble_fn=lambda _req: {
            "source_id": "SYN-1",
            "items": [{"source_id": artifact_id} for artifact_id in assemble_ids],
            "bundle": (" ".join(["SYN-1", *assemble_ids]) + " ")
            + ("assemble context word " * 500),
        },
        list_relationships_fn=lambda *_a, **_k: (),
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=citation_context,
        graph_paths=["erpnext/graph.json"],
        graphify_bin="graphify",
        graphify_query="impact",
        retrieve_fn=lambda **_k: retrieval,
        max_input_length=10_000,
    )
    gaps = result.prediction["product_gaps"]
    query = ask.calls[0][0].query
    graphify_block = query.split("Graphify evidence:", 1)[1]
    selected_count = 0
    for gap in gaps:
        if isinstance(gap, str) and gap.startswith("graphify_selected_count="):
            selected_count = int(gap.split("=", 1)[1])
    visible = [
        hit
        for hit in hits
        if f"- {hit.label} src={hit.source_file}" in graphify_block
    ]
    assert result.query_truncated is False
    assert "graphify_lane_truncated" not in gaps
    assert selected_count > 0
    assert len(visible) == selected_count
    assert len(query) <= 10_000


def test_config_b_fails_closed_on_graphify_error() -> None:
    def _boom(**_kwargs: Any) -> GraphifyRetrieval:
        raise GraphifyCliError("Graphify CLI missing")

    with pytest.raises(ConfigBRunnerError, match="Graphify CLI missing"):
        run_config_b_case(
            _ctx(),
            planning_snapshot={
                "planning_revision_id": "rev-1",
                "content_hash": "h1",
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "revision_at": "2023-01-01T00:00:00Z",
            },
            assemble_fn=lambda _req: {"bundle": "ok"},
            list_relationships_fn=lambda *_a, **_k: (),
            ask=_FakeAsk(_ANSWER),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            graph_paths=["missing.json"],
            graphify_bin="graphify",
            graphify_query="sales order",
            retrieve_fn=_boom,
        )


def test_config_b_acceptance_rejects_current_content_snapshot() -> None:
    with pytest.raises(ConfigBRunnerError, match="historical|acceptance|reconstructable"):
        run_config_b_case(
            _ctx(),
            planning_snapshot={
                "planning_revision_id": "rev-SYN-1-deadbeef",
                "content_hash": "h1",
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "revision_at": "2023-01-01T00:00:00Z",
                "snapshot_origin": "current_content",
            },
            assemble_fn=lambda _req: {"bundle": "ok"},
            list_relationships_fn=lambda *_a, **_k: (),
            ask=_FakeAsk(_ANSWER),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            graph_paths=["shopnova/graph.json"],
            graphify_bin="graphify",
            graphify_query="sales order",
            retrieve_fn=lambda **_k: _graphify_hit(),
            evaluation_mode="acceptance",
        )


def test_config_b_rejects_non_reconstructable_snapshot() -> None:
    with pytest.raises(ConfigBRunnerError, match="reconstructable"):
        run_config_b_case(
            _ctx(),
            planning_snapshot={
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "revision_at": "2023-01-01T00:00:00Z",
            },
            assemble_fn=lambda _req: {"bundle": "ok"},
            list_relationships_fn=lambda *_a, **_k: (),
            ask=_FakeAsk(_ANSWER),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            graph_paths=["shopnova/graph.json"],
            graphify_bin="graphify",
            graphify_query="sales order",
            retrieve_fn=lambda **_k: _graphify_hit(),
        )


def test_config_b_rejects_graphify_revision_after_cutoff() -> None:
    retrieval = GraphifyRetrieval(
        query="sales order",
        hits=_graphify_hit().hits,
        raw_outputs=_graphify_hit().raw_outputs,
        commands=_graphify_hit().commands,
        elapsed_ms=12.0,
        revision_at="2025-01-01T00:00:00Z",
    )
    with pytest.raises(ConfigBRunnerError, match="after evidence cutoff"):
        run_config_b_case(
            _ctx(),
            planning_snapshot={
                "planning_revision_id": "rev-1",
                "content_hash": "h1",
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "revision_at": "2023-01-01T00:00:00Z",
            },
            assemble_fn=lambda _req: {"bundle": "ok"},
            list_relationships_fn=lambda *_a, **_k: (),
            ask=_FakeAsk(_ANSWER),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            graph_paths=["shopnova/graph.json"],
            graphify_bin="graphify",
            graphify_query="sales order",
            retrieve_fn=lambda **_k: retrieval,
        )
