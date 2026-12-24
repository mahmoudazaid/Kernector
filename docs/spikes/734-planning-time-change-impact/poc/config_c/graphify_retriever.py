"""Graphify-only rewrite/retrieve stand-in for Config C isolation.

This evaluation adapter returns selected Graphify hits as ScoredChunks and
never touches vector stores, embedders, or query rewriters.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Sequence

from application.contracts import RewriteRetrieveResponse
from domain.knowledge import DocumentChunk, ScoredChunk, SourceMetadata, SourceReference

from poc.graphify_cli import (
    GraphifyEvidenceSelection,
    GraphifyHit,
    GraphifyRetrieval,
    select_graphify_evidence,
)


@dataclass
class RetrievalProbe:
    """Instrumentation proving residual RAG paths did or did not fire."""

    retriever_class: str = ""
    vector_store_calls: int = 0
    embedder_calls: int = 0
    rewriter_calls: int = 0
    chat_calls: int = 0
    generation_hit_ids: list[str] = field(default_factory=list)

    def mark_vector(self) -> None:
        self.vector_store_calls += 1

    def mark_embed(self) -> None:
        self.embedder_calls += 1

    def mark_rewrite(self) -> None:
        self.rewriter_calls += 1

    def mark_chat(self) -> None:
        self.chat_calls += 1


def _hit_to_scored(hit: GraphifyHit, *, index: int, score: float) -> ScoredChunk:
    source_id = hit.evidence_id
    content = (
        f"{hit.label}\nsrc={hit.source_file}\nloc={hit.location}\n"
        f"repo={hit.repo_id}\norigin={hit.origin}\nrelation={hit.relation}"
    )
    chunk = DocumentChunk(
        metadata=SourceMetadata(
            reference=SourceReference(source_id=source_id, source_type="graphify"),
            title=hit.label,
            provider="graphify-cli",
            content_format="text",
            updated_at=datetime.now(tz=UTC),
            extra={
                "repo_id": str(hit.repo_id or ""),
                "source_file": str(hit.source_file or ""),
                "location": str(hit.location or ""),
                "origin": str(hit.origin or ""),
            },
        ),
        index=index,
        content=content,
    )
    return ScoredChunk(chunk=chunk, score=score)


class GraphifyEvidenceRetriever:
    """Duck-typed RewriteAndRetrieveKnowledge that serves Graphify evidence only."""

    def __init__(
        self,
        retrieval: GraphifyRetrieval | GraphifyEvidenceSelection,
        *,
        probe: RetrievalProbe | None = None,
        max_chars: int = 3500,
        selected_hits: Sequence[GraphifyHit] | None = None,
    ) -> None:
        if isinstance(retrieval, GraphifyEvidenceSelection):
            self._selection = retrieval
        else:
            self._selection = select_graphify_evidence(
                retrieval, max_chars=max_chars
            )
        if selected_hits is not None:
            # Preserve caller-chosen ordered hits (already bounded).
            ranked = [
                (hit, idx, float(len(selected_hits) - idx))
                for idx, hit in enumerate(selected_hits)
            ]
            self._selection = GraphifyEvidenceSelection(
                query=self._selection.query,
                selected=tuple(ranked),
                dropped=self._selection.dropped,
                used_chars=self._selection.used_chars,
                max_chars=self._selection.max_chars,
                retrieval=self._selection.retrieval,
            )
        self._probe = probe or RetrievalProbe()
        self._probe.retriever_class = type(self).__name__

    @property
    def probe(self) -> RetrievalProbe:
        return self._probe

    @property
    def selection(self) -> GraphifyEvidenceSelection:
        return self._selection

    def execute(self, request: Any) -> RewriteRetrieveResponse:
        """Return Graphify hits; never rewrite or vector-search.

        Args:
            request (Any): Retrieve-like request (query/limit ignored for content).

        Returns:
            RewriteRetrieveResponse: Graphify-backed scored chunks.
        """
        # Intentionally do not touch rewriter / embedder / vector store.
        hits = [
            _hit_to_scored(hit, index=rank, score=max(score, 0.01))
            for hit, rank, score in self._selection.selected
        ]
        limit = getattr(request, "limit", None) or len(hits)
        hits = hits[: int(limit)]
        self._probe.generation_hit_ids = [hit.chunk.source_id for hit in hits]
        query = str(getattr(request, "query", "") or self._selection.query)
        return RewriteRetrieveResponse(
            hits=tuple(hits),
            original_query=query,
            rewritten_query=query,
        )
