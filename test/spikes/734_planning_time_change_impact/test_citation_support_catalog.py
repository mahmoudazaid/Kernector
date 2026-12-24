"""Citation support catalog in impact queries — fail-closed identity preserved."""

from __future__ import annotations

from typing import Any

from application.contracts import AskRequest
from contracts.citation_validation import CitationContext, EvidenceIndexEntry
from poc.citation_catalog import (
    format_citation_support_catalog,
    visible_citation_ids,
)
from poc.eval_context import EvalRunContext
from poc.impact_reasoner import build_impact_query, parse_impact_answer
from poc.prompts import IMPACT_PROMPT_KEY, impact_prompt_content_hash
from poc.runner import run_config_a_case


def _ctx() -> EvalRunContext:
    return EvalRunContext(
        workspace_id="ws",
        project_id="proj",
        caller=object(),
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        case_id="case-1",
        source_id="SYN-1",
        query="impact?",
        pins={
            "config": "A",
            "adapter_version": "0.1.0",
            "dataset_sha256": "a" * 64,
            "commit_sha": "b" * 40,
            "working_tree_dirty": False,
            "model_id": "test-model",
            "model_version": "1",
            "prompt_content_hashes": {
                IMPACT_PROMPT_KEY: impact_prompt_content_hash()
            },
            "decoding": {"temperature": 0.0, "top_p": 1.0, "max_tokens": 512},
            "retrieval_limit": 8,
            "assemble_token_budget": 4000,
            "case_set_version": "v0-synthetic",
            "gt_freeze_id": None,
            "cluster_key": "epic",
            "ci_method": "cluster_bootstrap",
        },
        index_root="/tmp/index",
        shopnova_eval_authorized=True,
    )


def _entry(
    artifact_id: str,
    *,
    supports: frozenset[str],
    kinds: frozenset[str],
) -> EvidenceIndexEntry:
    return EvidenceIndexEntry(
        artifact_id=artifact_id,
        workspace_id="ws",
        project_id="proj",
        revision_at="2023-01-01T00:00:00Z",
        content="evidence",
        supports_targets=supports,
        supports_kinds=kinds,
    )


def _context(*entries: EvidenceIndexEntry) -> CitationContext:
    index = {entry.artifact_id: entry for entry in entries}
    return CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset(index),
        index=index,
    )


class _FakeAsk:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: list[Any] = []

    def execute(self, request: Any, settings: Any = None) -> Any:
        self.calls.append((request, settings))

        class _Resp:
            def __init__(self, text: str) -> None:
                self.answer = text
                self.run = {"outcome": "success"}

        return _Resp(self.answer)


def test_catalog_lists_validator_supports_and_kinds() -> None:
    context = _context(
        _entry(
            "art-1",
            supports=frozenset({"WI-1", "SYN-1"}),
            kinds=frozenset({"work_item"}),
        ),
        _entry(
            "graphify|shopnova/file.py|L1|Hook",
            supports=frozenset(),
            kinds=frozenset(),
        ),
    )
    catalog = format_citation_support_catalog(
        context,
        visible_ids=("art-1", "graphify|shopnova/file.py|L1|Hook"),
    )
    assert "art-1 kinds=work_item supports=SYN-1,WI-1" in catalog
    assert (
        "graphify|shopnova/file.py|L1|Hook kinds=(none) supports=(none)"
        in catalog
    )
    assert "unrelated-art" not in catalog


def test_visible_ids_prefer_evidence_present_in_supplied_context() -> None:
    context = _context(
        _entry("art-1", supports=frozenset({"WI-1"}), kinds=frozenset({"work_item"})),
        _entry("art-hidden", supports=frozenset({"WI-9"}), kinds=frozenset({"test"})),
    )
    visible = visible_citation_ids(
        context,
        assemble_bundle={"source_id": "art-1"},
        relationship_items=(),
        assemble_summary="{'source_id': 'art-1'}",
        relationship_summary="[]",
        source_id="SYN-1",
    )
    assert "art-1" in visible
    assert "art-hidden" not in visible


def test_build_impact_query_includes_catalog_without_changing_validator() -> None:
    catalog = "art-1 kinds=work_item supports=WI-1"
    query, truncated = build_impact_query(
        planning_snapshot={"planning_revision_id": "rev-1"},
        assemble_summary="art-1 content",
        relationship_summary="",
        citation_catalog=catalog,
    )
    assert truncated is False
    assert "Citation support catalog:" in query
    assert catalog in query
    assert "supports list includes the claimed target_id" in query
    assert "Citing only the claimed target_id is insufficient" in query
    assert "abstain" in query.lower()


def test_runner_query_exposes_citation_support_catalog() -> None:
    answer = (
        '{"impacts": [{"kind": "work_item", "target_id": "WI-1", '
        '"evidence_refs": ["art-1"]}], "abstained_dimensions": [], '
        '"unsupported_dimensions": [], "no_impact": false, "product_gaps": []}'
    )
    ask = _FakeAsk(answer)
    result = run_config_a_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        assemble_fn=lambda request: {"source_id": "art-1"},
        list_relationships_fn=lambda project_id, key, filters=None: [],
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_context(
            _entry(
                "art-1",
                supports=frozenset({"WI-1"}),
                kinds=frozenset({"work_item"}),
            )
        ),
    )
    query = ask.calls[0][0].query
    assert "Citation support catalog:" in query
    assert "art-1 kinds=work_item supports=WI-1" in query
    assert "Citing only the claimed target_id is insufficient" in query
    assert result.citations_valid is True


def test_overlap_and_unsupported_citations_still_fail_closed() -> None:
    overlap = (
        '{"impacts": [{"kind": "conflict", "target_id": "C-1", '
        '"evidence_refs": ["art-1"]}], "abstained_dimensions": ["conflicts"], '
        '"unsupported_dimensions": [], "no_impact": false, "product_gaps": []}'
    )
    pred = parse_impact_answer(
        overlap,
        case_id="c1",
        adapter_version="0.1.0",
        pins={"config": "A"},
    )
    assert pred["impacts"] == []
    assert "invalid_model_answer" in pred["product_gaps"]

    ask = _FakeAsk(
        '{"impacts": [{"kind": "requirement", "target_id": "REQ-9", '
        '"evidence_refs": ["art-1"]}], "abstained_dimensions": [], '
        '"unsupported_dimensions": [], "no_impact": false, "product_gaps": []}'
    )
    result = run_config_a_case(
        _ctx(),
        planning_snapshot={
            "planning_revision_id": "rev-1",
            "content_hash": "h1",
            "evidence_cutoff_at": "2024-01-01T00:00:00Z",
            "revision_at": "2023-01-01T00:00:00Z",
        },
        assemble_fn=lambda request: {"source_id": "art-1"},
        list_relationships_fn=lambda project_id, key, filters=None: [],
        ask=ask,
        ask_request_factory=lambda **kwargs: AskRequest(**kwargs),
        citation_context=_context(
            _entry(
                "art-1",
                supports=frozenset({"WI-1"}),
                kinds=frozenset({"work_item"}),
            )
        ),
    )
    assert result.citations_valid is False
    assert result.citation_error is not None
