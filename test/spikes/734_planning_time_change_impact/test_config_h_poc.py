"""H1/H2: Graphify paths plus persisted Config D oasdiff evidence."""

from __future__ import annotations

from typing import Any

import pytest

from application.contracts import AskRequest
from contracts.citation_validation import CitationContext, EvidenceIndexEntry
from poc.config_h.runner import ConfigHRunnerError, run_config_h1_case, run_config_h2_case
from poc.eval_context import EvalRunContext
from poc.graphify_cli import GraphifyHit, GraphifyRetrieval
from poc.prompts import IMPACT_PROMPT_KEY, impact_prompt_content_hash

BASELINE = b'{"openapi":"3.0.0","info":{"title":"pets","version":"1.0.0"},"paths":{}}'
CANDIDATE = b'{"openapi":"3.0.0","info":{"title":"pets","version":"1.1.0"},"paths":{}}'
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


def _pins(config: str) -> dict[str, Any]:
    return {
        "config": config,
        "adapter_version": f"0.1.0-{config.lower()}",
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


def _d_pins() -> dict[str, Any]:
    pins = _pins("D")
    pins["adapter_version"] = "0.1.0-d"
    pins["model_id"] = "none"
    pins["model_version"] = "none"
    pins["prompt_content_hashes"] = {}
    pins["decoding"] = {}
    pins["retrieval_limit"] = 0
    pins["assemble_token_budget"] = 0
    return pins


def _ctx(config: str) -> EvalRunContext:
    return EvalRunContext(
        workspace_id="ws",
        project_id="proj",
        caller=object(),
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        case_id=f"case-{config.lower()}",
        source_id="SYN-1",
        query="impact?",
        pins=_pins(config),
        index_root="/tmp/index",
        shopnova_eval_authorized=True,
    )


def _citation_ctx(supports: bool = True) -> CitationContext:
    entry = EvidenceIndexEntry(
        artifact_id="art-1",
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="supports WI-1",
        supports_targets=frozenset({"WI-1"} if supports else {"OTHER"}),
        supports_kinds=frozenset({"work_item"}),
    )
    return CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({"art-1"}),
        index={"art-1": entry},
    )


def _ingest_pair():
    ids = iter(("rev-base", "rev-cand"))

    def _fn(**_kwargs: Any) -> dict[str, str]:
        return {"revision_id": next(ids)}

    return _fn


def _compare(**kwargs: Any) -> dict[str, Any]:
    return {
        "availability": "available",
        "finding_count": 1,
        "change_ids": ["chg-1"],
        "baseline_revision_id": kwargs["baseline_revision_id"],
        "candidate_revision_id": kwargs["candidate_revision_id"],
    }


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
        elapsed_ms=4.0,
    )


def test_h1_requires_config_d_evidence() -> None:
    with pytest.raises(ConfigHRunnerError, match="Config D"):
        run_config_h1_case(
            _ctx("H1"),
            planning_snapshot={
                "planning_revision_id": "rev-1",
                "content_hash": "h1",
                "evidence_cutoff_at": "2024-01-01T00:00:00Z",
                "revision_at": "2023-01-01T00:00:00Z",
            },
            contract_id="pets",
            baseline_bytes=b"",
            candidate_bytes=CANDIDATE,
            d_pins=_d_pins(),
            assemble_fn=lambda _req: {"bundle": "ok"},
            list_relationships_fn=lambda *_a, **_k: (),
            ask=_FakeAsk(_ANSWER),
            ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
            citation_context=_citation_ctx(),
            graph_paths=["shopnova/graph.json"],
            graphify_bin="graphify",
            graphify_query="sales order",
            ingest_fn=_ingest_pair(),
            compare_fn=_compare,
            retrieve_fn=lambda **_k: _hit(),
        )


def test_h1_combines_graphify_rag_and_oasdiff_evidence() -> None:
    ask = _FakeAsk(_ANSWER)
    result = run_config_h1_case(
        _ctx("H1"),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        contract_id="pets",
        baseline_bytes=BASELINE,
        candidate_bytes=CANDIDATE,
        d_pins=_d_pins(),
        assemble_fn=lambda _req: {"bundle": "ok"},
        list_relationships_fn=lambda *_a, **_k: (),
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
        graph_paths=["shopnova/graph.json"],
        graphify_bin="graphify",
        graphify_query="sales order",
        ingest_fn=_ingest_pair(),
        compare_fn=_compare,
        retrieve_fn=lambda **_k: _hit(),
    )
    assert result.config == "H1"
    assert result.prediction["config"] == "H1"
    assert result.contract_evidence["finding_count"] == 1
    assert result.graphify_hit_count == 1
    assert result.citations_valid is True
    query = ask.calls[0][0].query
    assert "oasdiff evidence:" in query
    assert "chg-1" in query


def test_h2_combines_graphify_primary_and_oasdiff_evidence() -> None:
    asks: list[_FakeAsk] = []

    def _ask_factory(_selection: Any) -> _FakeAsk:
        ask = _FakeAsk(_ANSWER)
        asks.append(ask)
        return ask

    result = run_config_h2_case(
        _ctx("H2"),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        contract_id="pets",
        baseline_bytes=BASELINE,
        candidate_bytes=CANDIDATE,
        d_pins=_d_pins(),
        ask=_FakeAsk(_ANSWER),
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_citation_ctx(),
        graph_paths=["shopnova/graph.json"],
        graphify_bin="graphify",
        graphify_query="sales order",
        ingest_fn=_ingest_pair(),
        compare_fn=_compare,
        retrieve_fn=lambda **_k: _hit(),
        # Isolation: Graphify-only ask; do not wrap a FakeAsk lacking
        # AskKnowledge._rewrite_and_retrieve.
        ask_factory=_ask_factory,
    )
    assert result.config == "H2"
    assert result.prediction["config"] == "H2"
    assert result.contract_evidence["baseline_revision_id"] == "rev-base"
    assert result.graphify_hit_count == 1
    query = asks[0].calls[0][0].query
    assert "oasdiff evidence:" in query
    assert "chg-1" in query
