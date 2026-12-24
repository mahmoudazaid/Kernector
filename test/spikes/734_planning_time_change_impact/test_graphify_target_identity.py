"""Graphify file identifiers cannot be used as Jira, requirement, or test targets."""

from __future__ import annotations

import pytest

from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    EvidenceIndexEntry,
    validate_citations_for_impact,
)
from contracts.predictions import PredictedImpact
from poc.graphify_cli import GraphifyHit, GraphifyRetrieval, merge_graphify_citation_evidence


def _hit() -> GraphifyHit:
    return GraphifyHit(
        label="hooks.py",
        source_file="shopnova/hooks.py",
        location="L1",
        graph_path="/tmp/shopnova_source/graphify-out/graph.json",
        command="graphify query",
        repo_id="shopnova_source",
        origin="query",
    )


def _context_with_graphify() -> tuple[CitationContext, str]:
    hit = _hit()
    base = CitationContext(
        workspace_id="ws",
        project_id="proj",
        evidence_cutoff_at="2024-01-01T00:00:00Z",
        authorized_artifact_ids=frozenset({"shopnova-eval/SHN:SHN-187"}),
        index={
            "shopnova-eval/SHN:SHN-187": EvidenceIndexEntry(
                artifact_id="shopnova-eval/SHN:SHN-187",
                workspace_id="ws",
                project_id="proj",
                revision_at="2023-12-01T00:00:00Z",
                content="planning ticket",
                supports_targets=frozenset({"shopnova-eval/SHN:SHN-187"}),
                supports_kinds=frozenset({"work_item", "requirement", "test"}),
            )
        },
    )
    context = merge_graphify_citation_evidence(
        base,
        GraphifyRetrieval(
            query="hooks",
            hits=(hit,),
            raw_outputs=(),
            commands=(),
            elapsed_ms=1.0,
        ),
        revision_at="2023-12-01T00:00:00Z",
    )
    return context, hit.evidence_id


@pytest.mark.parametrize("kind", ["work_item", "requirement", "test"])
def test_graphify_id_as_target_fails_closed(kind: str) -> None:
    context, evidence_id = _context_with_graphify()
    impact = PredictedImpact(
        kind=kind,
        target_id=evidence_id,
        evidence_refs=(evidence_id, "shopnova-eval/SHN:SHN-187"),
        confidence=0.4,
    )
    with pytest.raises(CitationValidationError, match="does not support"):
        validate_citations_for_impact(impact, context=context)


def test_graphify_file_path_as_requirement_target_fails_closed() -> None:
    context, evidence_id = _context_with_graphify()
    impact = PredictedImpact(
        kind="requirement",
        target_id="shopnova/hooks.py",
        evidence_refs=(evidence_id, "shopnova-eval/SHN:SHN-187"),
        confidence=0.4,
    )
    with pytest.raises(CitationValidationError, match="does not support"):
        validate_citations_for_impact(impact, context=context)
