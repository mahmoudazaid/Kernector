"""Graphify evidence IDs must resolve in the citation index without relaxing support."""

from __future__ import annotations

import pytest

from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    validate_citations_for_impact,
)
from contracts.predictions import PredictedImpact
from poc.graphify_cli import GraphifyHit, GraphifyRetrieval, format_graphify_evidence
from poc.graphify_cli import merge_graphify_citation_evidence


def _jira_context() -> CitationContext:
    return CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({"shopnova-eval/SHN:SHN-187"}),
        index={},
    )


def _hit() -> GraphifyHit:
    return GraphifyHit(
        label="sre_list.js",
        source_file="shopnova/public/js/sre_list.js",
        location="L1",
        graph_path="/tmp/shopnova_source/graphify-out/graph.json",
        command="graphify query",
        repo_id="shopnova_source",
        origin="query",
    )


def test_retrieved_graphify_id_resolves_but_does_not_support_jira_claim() -> None:
    hit = _hit()
    retrieval = GraphifyRetrieval(
        query="stock reservation",
        hits=(hit,),
        raw_outputs=(),
        commands=(),
        elapsed_ms=1.0,
    )
    context = merge_graphify_citation_evidence(
        _jira_context(),
        retrieval,
        revision_at="2023-12-01T00:00:00Z",
    )
    assert hit.evidence_id in context.index
    assert hit.evidence_id in format_graphify_evidence(retrieval) or hit.label in (
        format_graphify_evidence(retrieval)
    )
    impact = PredictedImpact(
        kind="requirement",
        target_id="SHN-187",
        evidence_refs=(hit.evidence_id,),
        confidence=0.5,
    )
    with pytest.raises(CitationValidationError, match="does not support"):
        validate_citations_for_impact(impact, context=context)


def test_unknown_graphify_like_citation_still_fails_closed() -> None:
    impact = PredictedImpact(
        kind="requirement",
        target_id="SHN-187",
        evidence_refs=("shopnova_source|shopnova/hooks.py|L1|hooks.py",),
        confidence=0.5,
    )
    with pytest.raises(CitationValidationError, match="does not resolve"):
        validate_citations_for_impact(impact, context=_jira_context())
