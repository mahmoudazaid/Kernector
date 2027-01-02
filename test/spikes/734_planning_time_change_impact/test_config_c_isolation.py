"""Config C must not invoke baseline RAG / vector / rewrite retrieval."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from application.contracts import AskRequest, RewriteRetrieveResponse
from contracts.citation_validation import CitationContext
from poc.config_c.graphify_retriever import GraphifyEvidenceRetriever, RetrievalProbe
from poc.config_c.runner import run_config_c_case
from poc.eval_context import EvalRunContext
from poc.graphify_cli import GraphifyHit, GraphifyRetrieval
from poc.prompts import IMPACT_PROMPT_KEY, impact_prompt_content_hash


class _Boom:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"prohibited retrieval path touched: {name}")


class _RecordingAsk:
    def __init__(self, rewrite_and_retrieve: Any) -> None:
        self.rewrite_and_retrieve = rewrite_and_retrieve
        self._rewrite_and_retrieve = rewrite_and_retrieve
        self.calls = 0
        self.last_hits: list[str] = []

    def execute(self, request: AskRequest, settings: Any = None) -> Any:
        self.calls += 1
        result = self._rewrite_and_retrieve.execute(
            SimpleNamespace(query=request.query, limit=request.retrieval_limit or 10)
        )
        self.last_hits = [hit.chunk.source_id for hit in result.hits]
        return SimpleNamespace(
            answer=(
                '{"impacts":[],"abstained_dimensions":'
                '["work_items","requirements","tests","conflicts"],'
                '"unsupported_dimensions":[],"no_impact":true,"product_gaps":[]}'
            ),
            run=SimpleNamespace(
                outcome="success",
                model="test",
                latency_ms=1,
                usage={},
                hit_count=len(result.hits),
                citation_count=0,
                query_rewritten=False,
                source_type="graphify",
            ),
        )


def _hit(label: str) -> GraphifyHit:
    return GraphifyHit(
        label=label,
        source_file=f"shopnova/{label}.py",
        location="L1",
        graph_path="/tmp/shopnova_source/graphify-out/graph.json",
        command="query",
        repo_id="shopnova_source",
        origin="query",
        is_seed=True,
    )


def _pins() -> dict[str, Any]:
    return {
        "config": "C",
        "prompt_content_hashes": {IMPACT_PROMPT_KEY: impact_prompt_content_hash()},
        "retrieval_limit": 8,
        "decoding": {},
    }


def test_graphify_retriever_returns_only_selected_evidence() -> None:
    probe = RetrievalProbe()
    retrieval = GraphifyRetrieval(
        query="order",
        hits=(_hit("OrderService"), _hit("Fulfillment")),
        raw_outputs=(),
        commands=(),
        elapsed_ms=1.0,
    )
    retriever = GraphifyEvidenceRetriever(retrieval, probe=probe, max_chars=2000)
    response = retriever.execute(SimpleNamespace(query="ignored", limit=10))
    assert isinstance(response, RewriteRetrieveResponse)
    assert len(response.hits) == 2
    assert all(hit.chunk.metadata.reference.source_type == "graphify" for hit in response.hits)
    assert probe.retriever_class == "GraphifyEvidenceRetriever"
    assert not hasattr(probe, "vector_store_calls")


def test_config_c_abstains_without_calling_ask_when_no_hits() -> None:
    ask = _RecordingAsk(_Boom())
    ctx = EvalRunContext(
        workspace_id="ws",
        project_id="proj",
        caller=SimpleNamespace(),
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        case_id="SHN-187",
        source_id="SHN-187",
        query="impact",
        pins=_pins(),
        index_root="/tmp",
        shopnova_eval_authorized=True,
    )

    def retrieve_fn(**_kwargs: Any) -> GraphifyRetrieval:
        return GraphifyRetrieval(
            query="x",
            hits=(),
            raw_outputs=(),
            commands=(),
            elapsed_ms=0.0,
        )

    result = run_config_c_case(
        ctx,
        planning_snapshot={
            "source_id": "SHN-187",
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        ask=ask,
        ask_request_factory=lambda **kw: AskRequest(
            query=kw["query"],
            prompt_key=kw.get("prompt_key"),
            retrieval_limit=kw.get("retrieval_limit"),
        ),
        citation_context=CitationContext(
            workspace_id="ws",
            project_id="proj",
            evidence_cutoff_at="2024-01-01T00:00:00Z",
            authorized_artifact_ids=frozenset(),
            index={},
        ),
        graph_paths=[],
        graphify_bin="/tmp/graphify",
        graphify_query="order",
        retrieve_fn=retrieve_fn,
        ask_factory=None,
    )
    assert result.ask_run is None
    assert ask.calls == 0
    assert result.rag_fallback_used is False
    assert "graphify_no_hits" in result.prediction["product_gaps"]


def test_config_c_uses_graphify_ask_factory_not_baseline_rag() -> None:
    probe = RetrievalProbe()
    boom_retrieve = _Boom()

    def ask_factory(selection: Any) -> Any:
        retriever = GraphifyEvidenceRetriever(
            selection,
            probe=probe,
            max_chars=2000,
            selected_hits=selection.hits,
        )
        assert boom_retrieve is not None
        return _RecordingAsk(retriever)

    ctx = EvalRunContext(
        workspace_id="ws",
        project_id="proj",
        caller=SimpleNamespace(),
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        case_id="SHN-187",
        source_id="SHN-187",
        query="impact",
        pins=_pins(),
        index_root="/tmp",
        shopnova_eval_authorized=True,
    )

    def retrieve_fn(**_kwargs: Any) -> GraphifyRetrieval:
        return GraphifyRetrieval(
            query="order",
            hits=(_hit("OrderService"),),
            raw_outputs=("NODE",),
            commands=("query",),
            elapsed_ms=1.0,
        )

    from contracts.citation_validation import CitationContext

    citation_context = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset(),
        index={},
    )

    result = run_config_c_case(
        ctx,
        planning_snapshot={
            "source_id": "SHN-187",
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        ask=_Boom(),
        ask_request_factory=lambda **kw: AskRequest(
            query=kw["query"],
            prompt_key=kw.get("prompt_key"),
            retrieval_limit=kw.get("retrieval_limit"),
        ),
        citation_context=citation_context,
        graph_paths=[],
        graphify_bin="/tmp/graphify",
        graphify_query="order",
        retrieve_fn=retrieve_fn,
        ask_factory=ask_factory,
    )
    assert result.rag_fallback_used is False
    assert "graphify_only_retrieval" in result.prediction["product_gaps"]
    assert "askknowledge_product_rag_still_invoked" not in result.prediction["product_gaps"]
