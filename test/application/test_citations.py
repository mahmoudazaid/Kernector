"""Unit tests for assembling Citation values from ScoredChunk hits."""

import pytest

from application.citations import build_citations
from application.contracts import Citation
from application.cross_workspace.retrieve import stamp_workspace_id
from application.errors import ApplicationValidationError
from domain.knowledge import (
    DocumentChunk,
    ScoredChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
)


def _hit(
    *,
    source_id: str = "doc-1",
    content: str = "chunk text",
    index: int = 0,
    score: float = 0.9,
) -> ScoredChunk:
    return ScoredChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(
                SourceReference(source_id, SourceType.KNOWLEDGE_DOCUMENT)
            ),
            index=index,
            content=content,
        ),
        score=score,
    )


def test_empty_hits_produce_empty_citations() -> None:
    assert build_citations(()) == ()


def test_single_hit_maps_to_citation_with_full_quote_and_index() -> None:
    reference = SourceReference("runbook-7", SourceType.KNOWLEDGE_DOCUMENT)
    hit = ScoredChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(reference),
            index=3,
            content="restart the worker process",
        ),
        score=0.85,
    )

    citations = build_citations((hit,))

    assert citations == (
        Citation(
            reference=reference,
            quote="restart the worker process",
            chunk_index=3,
        ),
    )
    assert citations[0].reference is hit.chunk.reference


def test_citations_preserve_hit_order() -> None:
    first = _hit(source_id="doc-a", content="alpha", index=0)
    second = _hit(source_id="doc-b", content="beta", index=1)

    citations = build_citations((first, second))

    assert citations == (
        Citation(
            reference=first.chunk.reference,
            quote="alpha",
            chunk_index=0,
        ),
        Citation(
            reference=second.chunk.reference,
            quote="beta",
            chunk_index=1,
        ),
    )


def test_duplicate_hits_produce_separate_citations() -> None:
    hit = _hit(source_id="doc-1", content="same chunk", index=2)

    citations = build_citations((hit, hit))

    expected = Citation(
        reference=hit.chunk.reference,
        quote="same chunk",
        chunk_index=2,
    )
    assert citations == (expected, expected)
    assert len(citations) == 2


def test_workspace_name_always_none_even_when_stamped() -> None:
    hit = stamp_workspace_id(_hit(source_id="doc-1"), "ws_a")
    citations = build_citations((hit,), require_workspace_id=True)
    assert citations[0].workspace_id == "ws_a"
    assert citations[0].workspace_name is None


def test_require_workspace_id_rejects_unstamped_hits() -> None:
    with pytest.raises(ApplicationValidationError, match="workspace_id"):
        build_citations((_hit(),), require_workspace_id=True)


def test_build_citations_leaves_adr0020_fields_none() -> None:
    citations = build_citations((_hit(),))
    citation = citations[0]
    assert citation.title is None
    assert citation.canonical_uri is None
    assert citation.location is None
    assert citation.source_revision is None
    assert citation.parent_source is None
    assert citation.navigation is None
