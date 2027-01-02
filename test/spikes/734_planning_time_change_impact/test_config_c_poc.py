"""Config C: Graphify-primary retrieval; empty hits abstain without RAG fallback."""

from __future__ import annotations

from typing import Any

import pytest

from application.contracts import AskRequest
from contracts.citation_validation import CitationContext, EvidenceIndexEntry
from poc.config_c.runner import ConfigCRunnerError, run_config_c_case
from poc.eval_context import EvalRunContext
from poc.graphify_cli import GraphifyHit, GraphifyRetrieval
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
        "config": "C",
        "adapter_version": "0.1.0-c",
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
        case_id="case-c",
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


def _empty() -> GraphifyRetrieval:
    return GraphifyRetrieval(
        query="no-match-query",
        hits=(),
        raw_outputs=("No nodes found",),
        commands=("graphify query no-match-query",),
        elapsed_ms=5.0,
    )


def _hit() -> GraphifyRetrieval:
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
        raw_outputs=("NODE SNOrderFulfillment",),
        commands=("graphify query sales order",),
        elapsed_ms=8.0,
    )


def test_config_c_empty_graphify_hits_abstain_without_ask() -> None:
    ask = _FakeAsk(_ANSWER)
    result = run_config_c_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
        graph_paths=["shopnova/graph.json"],
        graphify_bin="graphify",
        graphify_query="no-match-query",
        retrieve_fn=lambda **_k: _empty(),
    )
    assert ask.calls == []
    assert result.ask_run is None
    assert result.rag_fallback_used is False
    assert result.prediction["config"] == "C"
    assert result.prediction["impacts"] == []
    assert "graphify_no_hits" in result.prediction["product_gaps"]
    assert "no_rag_fallback" in result.prediction["product_gaps"]


def test_config_c_uses_graphify_evidence_without_assemble() -> None:
    ask = _FakeAsk(_ANSWER)
    ask._rewrite_and_retrieve = object()  # seam expected by isolation wrapper

    result = run_config_c_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
        graph_paths=["shopnova/graph.json"],
        graphify_bin="graphify",
        graphify_query="sales order",
        retrieve_fn=lambda **_k: _hit(),
    )
    assert ask.calls
    query = ask.calls[0][0].query
    assert "Kernector RAG assemble was not invoked" in query
    assert "SNOrderFulfillment" in query or "Selected Graphify hits" in query
    assert result.rag_fallback_used is False
    assert "no_assemble_rag" in result.prediction["product_gaps"]
    assert "graphify_only_retrieval" in result.prediction["product_gaps"]
    assert "askknowledge_product_rag_still_invoked" not in result.prediction["product_gaps"]
    assert result.prediction["config"] == "C"


def test_config_c_keeps_selected_graphify_hits_in_query_after_catalog() -> None:
    """Selected Graphify hits must stay visible in the Config C user query."""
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
        for i in range(20)
    )
    retrieval = GraphifyRetrieval(
        query="sales order",
        hits=hits,
        raw_outputs=(),
        commands=("graphify query sales order",),
        elapsed_ms=1.0,
    )
    ask = _FakeAsk(_ANSWER)
    ask._rewrite_and_retrieve = object()
    result = run_config_c_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
        graph_paths=["shopnova/graph.json"],
        graphify_bin="graphify",
        graphify_query="sales order",
        retrieve_fn=lambda **_k: retrieval,
        max_input_length=10_000,
    )
    query = ask.calls[0][0].query
    assert "Citation support catalog:" in query
    assert result.selection is not None
    selected_ids = {hit.evidence_id for hit in result.selection.hits}
    assert selected_ids
    for hit in result.selection.hits:
        assert f"- {hit.label} src={hit.source_file}" in query
        assert f"{hit.evidence_id} kinds=(none) supports=(none)" in query
    assert result.rag_fallback_used is False
    assert "no_assemble_rag" in result.prediction["product_gaps"]
    assert "graphify_only_retrieval" in result.prediction["product_gaps"]


def test_config_c_acceptance_rejects_current_content_snapshot() -> None:
    with pytest.raises(ConfigCRunnerError, match="historical|acceptance|reconstructable"):
        run_config_c_case(
            _ctx(),
            planning_snapshot={
                "planning_revision_id": "rev-SYN-1-deadbeef",
                "content_hash": "h1",
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "revision_at": "2023-01-01T00:00:00Z",
                "snapshot_origin": "current_content",
            },
            ask=_FakeAsk(_ANSWER),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            graph_paths=["shopnova/graph.json"],
            graphify_bin="graphify",
            graphify_query="sales order",
            retrieve_fn=lambda **_k: _hit(),
            evaluation_mode="acceptance",
        )


def test_config_c_rejects_non_reconstructable_snapshot() -> None:
    with pytest.raises(ConfigCRunnerError, match="reconstructable"):
        run_config_c_case(
            _ctx(),
            planning_snapshot={
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "revision_at": "2023-01-01T00:00:00Z",
            },
            ask=_FakeAsk(_ANSWER),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            graph_paths=["shopnova/graph.json"],
            graphify_bin="graphify",
            graphify_query="sales order",
            retrieve_fn=lambda **_k: _hit(),
        )


def test_config_c_rejects_graphify_revision_after_cutoff() -> None:
    retrieval = GraphifyRetrieval(
        query="sales order",
        hits=_hit().hits,
        raw_outputs=_hit().raw_outputs,
        commands=_hit().commands,
        elapsed_ms=8.0,
        revision_at="2025-01-01T00:00:00Z",
    )
    with pytest.raises(ConfigCRunnerError, match="after evidence cutoff"):
        run_config_c_case(
            _ctx(),
            planning_snapshot={
                "planning_revision_id": "rev-1",
                "content_hash": "h1",
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "revision_at": "2023-01-01T00:00:00Z",
            },
            ask=_FakeAsk(_ANSWER),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            graph_paths=["shopnova/graph.json"],
            graphify_bin="graphify",
            graphify_query="sales order",
            retrieve_fn=lambda **_k: retrieval,
        )
