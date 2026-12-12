"""Import-order smoke tests for citations package cycle safety (ADR 0020)."""

from __future__ import annotations


def test_contracts_then_build_citations_import_order() -> None:
    from application.contracts import Citation
    from application.citations import build_citations
    from domain.knowledge import SourceReference, SourceType

    citation = Citation(SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT))
    assert citation.location is None
    assert build_citations(()) == ()


def test_build_citations_then_contracts_import_order() -> None:
    from application.citations import build_citations
    from application.contracts import Citation
    from domain.knowledge import SourceReference, SourceType

    assert build_citations(()) == ()
    citation = Citation(SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT))
    assert citation.navigation is None
