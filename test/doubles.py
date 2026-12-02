"""Shared test doubles for the ingest suites.

Not collected by pytest: the basename lacks the `test_` prefix. Imported as
`from test.doubles import ...`, which works because `test/__init__.py` exists
and `pythonpath = ["."]` puts the repo root ahead of the stdlib `test` package
— the same mechanism `test/domain/test_domain_boundaries.py` uses to reach
`test.architecture.import_scan`.
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import replace
from math import isfinite

from domain.knowledge import (
    ChunkPage,
    DocumentChunk,
    EmbeddedChunk,
    ScoredChunk,
    SourceMetadata,
    SourceReference,
    Vector,
    chunk_content_sha256,
)
from domain.errors import QueryRewriterError, VectorStoreError

_DIMENSION = 4


def vector_for(text: str) -> list[float]:
    """The vector `StubEmbeddingModel` assigns to `text`.

    Public so a test can name the vector a chunk should have been paired with
    instead of re-deriving it.

    Every component is >= 1.0, so the result is never the zero vector: cosine
    distance is undefined for a zero vector and the integration suite embeds
    through real Chroma. Derived from SHA-256 rather than the built-in `hash()`,
    which is salted per process and would differ between runs.
    """
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return [1.0 + digest[index] for index in range(_DIMENSION)]


class StubEmbeddingModel:
    """An EmbeddingModel that is deterministic and offline.

    The same text always yields the same vector, and every vector has the same
    width, which the Chroma adapter requires within one batch.
    """

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Vector]:
        return [vector_for(text) for text in texts]

    def embed_query(self, text: str) -> Vector:
        return vector_for(text)


class RecordingEmbeddingModel(StubEmbeddingModel):
    """Records embed payloads so orchestration tests can observe them.

    ``InMemoryVectorStore.search`` ignores the query vector, so ranking cannot
    prove which query was embedded; assert against ``queries`` instead.
    Assert document reuse against ``document_batches`` (exact texts per call).
    """

    def __init__(self) -> None:
        self.queries: list[str] = []
        self.document_batches: list[list[str]] = []

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Vector]:
        self.document_batches.append(list(texts))
        return super().embed_documents(texts)

    def embed_query(self, text: str) -> Vector:
        self.queries.append(text)
        return super().embed_query(text)


class StubQueryRewriter:
    """A QueryRewriter that returns a fixed rewritten string."""

    def __init__(self, rewritten: str) -> None:
        self._rewritten = rewritten

    def rewrite(self, query: str) -> str:
        return self._rewritten


class FailingQueryRewriter:
    """A QueryRewriter that raises ``QueryRewriterError``."""

    def rewrite(self, query: str) -> str:
        raise QueryRewriterError("rewrite provider is unavailable")


class BlankQueryRewriter:
    """A nonconforming QueryRewriter that returns a blank string."""

    def rewrite(self, query: str) -> str:
        return ""


class WrongLengthEmbeddingModel:
    """An EmbeddingModel that returns the wrong number of vectors.

    `offset` is added to the batch size: -1 drops a vector, +1 invents one. The
    vectors it does return are individually valid — right width, non-zero,
    finite — so nothing but an explicit count check catches the defect.
    """

    def __init__(self, offset: int) -> None:
        self._offset = offset

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Vector]:
        wanted = max(len(texts) + self._offset, 0)
        return [vector_for(f"filler-{index}") for index in range(wanted)]

    def embed_query(self, text: str) -> Vector:
        return vector_for(text)


class EmbeddingUnavailable(RuntimeError):
    """Stands in for a provider outage raised by `FailingEmbeddingModel`."""


class FailingEmbeddingModel:
    """An EmbeddingModel that fails before returning anything.

    The use case must let this propagate unchanged and must not have mutated
    the store on the way out.
    """

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Vector]:
        raise EmbeddingUnavailable("embedding provider is unavailable")

    def embed_query(self, text: str) -> Vector:
        raise EmbeddingUnavailable("embedding provider is unavailable")


def record_key(chunk: DocumentChunk) -> tuple[str, str, int]:
    """The identity `InMemoryVectorStore` stores a chunk under.

    Mirrors the `(source_type, source_id, chunk_index)` identity the Chroma
    adapter hashes into its record IDs, so this double replaces a re-upserted
    chunk in place exactly as the real store does.
    """
    reference = chunk.reference
    return (str(reference.source_type), reference.source_id, chunk.index)


def _matches_extra_filters(
    chunk: DocumentChunk, metadata_filters: Mapping[str, str]
) -> bool:
    """Exact-match AND over `SourceMetadata.extra`; missing key ⇒ non-match."""
    extra = chunk.metadata.extra
    return all(extra.get(key) == value for key, value in metadata_filters.items())


def _replace_source_metadata(
    records: dict[tuple[str, str, int], EmbeddedChunk],
    reference: SourceReference,
    metadata: SourceMetadata,
) -> int:
    """Rewrite one source's metadata in place, as the real stores do."""
    if metadata.reference != reference:
        raise VectorStoreError("metadata.reference must equal reference")
    scope = (str(reference.source_type), reference.source_id)
    keys = [key for key in records if key[:2] == scope]
    for key in keys:
        item = records[key]
        records[key] = replace(item, chunk=replace(item.chunk, metadata=metadata))
    return len(keys)


class InMemoryVectorStore:
    """A dict-backed VectorStore, so use-case tests need no real store.

    `records` is public: assert against stored state, never against which
    private helpers were called.

    `search` returns matching records in insertion order, NOT by similarity, and
    ignores the query vector entirely. Ranking is the Chroma adapter's behavior
    and `test/infrastructure/vectorstore/test_chroma.py` owns it; never assert
    ranking through this double. Filters address `SourceMetadata.extra` only and
    are applied before the limit.
    """

    def __init__(self) -> None:
        self.records: dict[tuple[str, str, int], EmbeddedChunk] = {}

    def upsert(self, embedded: Sequence[EmbeddedChunk]) -> None:
        for item in embedded:
            self.records[record_key(item.chunk)] = item

    def search(
        self,
        vector: Vector,
        limit: int,
        *,
        metadata_filters: Mapping[str, str] | None = None,
    ) -> Sequence[ScoredChunk]:
        if limit <= 0:
            return ()
        filters = metadata_filters or {}
        matched = (
            item
            for item in self.records.values()
            if not filters or _matches_extra_filters(item.chunk, filters)
        )
        return tuple(
            ScoredChunk(chunk=item.chunk, score=1.0)
            for item in list(matched)[:limit]
        )

    def update_source_metadata(
        self, reference: SourceReference, metadata: SourceMetadata
    ) -> int:
        return _replace_source_metadata(self.records, reference, metadata)

    def delete_source(self, reference: SourceReference) -> None:
        scope = (str(reference.source_type), reference.source_id)
        for key in [key for key in self.records if key[:2] == scope]:
            del self.records[key]

    def list_source_chunks(
        self,
        reference: SourceReference,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> ChunkPage:
        if isinstance(limit, bool) or (limit is not None and not isinstance(limit, int)):
            raise VectorStoreError(f"limit must be an int or None, got {limit!r}")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise VectorStoreError(f"offset must be a non-negative int, got {offset!r}")
        scope = (str(reference.source_type), reference.source_id)
        matched = [
            item.chunk
            for key, item in self.records.items()
            if key[:2] == scope
        ]
        ordered = sorted(matched, key=lambda chunk: chunk.index)
        if limit is None:
            page = ordered[offset:]
            return ChunkPage(chunks=tuple(page), has_more=False)
        if limit <= 0:
            return ChunkPage(chunks=(), has_more=False)
        page = ordered[offset : offset + limit]
        return ChunkPage(
            chunks=tuple(page),
            has_more=len(ordered) > offset + limit,
        )

    def find_embeddings(
        self,
        chunk_hashes: Sequence[str],
        embedding_profile: str,
    ) -> Mapping[str, Vector]:
        if not isinstance(embedding_profile, str) or not embedding_profile.strip():
            raise VectorStoreError(
                f"embedding_profile must be a non-empty string, got "
                f"{embedding_profile!r}"
            )
        if isinstance(chunk_hashes, (str, bytes)) or not isinstance(
            chunk_hashes, Sequence
        ):
            raise VectorStoreError(
                f"chunk_hashes must be a sequence of strings, got {chunk_hashes!r}"
            )
        if not chunk_hashes:
            return {}
        wanted = {value for value in chunk_hashes if isinstance(value, str)}
        candidates: dict[str, list[tuple[float, ...]]] = {
            digest: [] for digest in wanted
        }
        for item in self.records.values():
            if item.embedding_profile != embedding_profile:
                continue
            digest = chunk_content_sha256(item.chunk.content)
            if digest not in candidates:
                continue
            raw = item.vector
            if (
                isinstance(raw, (str, bytes))
                or not isinstance(raw, Sequence)
                or not raw
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in raw)
                or any(not isfinite(float(v)) for v in raw)
            ):
                continue
            candidates[digest].append(tuple(float(v) for v in raw))
        found: dict[str, Vector] = {}
        for digest, vectors in candidates.items():
            if not vectors:
                continue
            first = vectors[0]
            if all(item == first for item in vectors[1:]):
                found[digest] = list(first)
        return found


class InMemoryLexicalIndex:
    """Dict-backed LexicalIndex for use-case tests (no BM25 dependency).

    ``search`` ranks by simple token overlap count (case-insensitive whitespace
    tokens), not BM25. Filters address ``SourceMetadata.extra`` only and apply
    before the limit. ``records`` is public for assertions.
    """

    def __init__(self) -> None:
        self.records: dict[tuple[str, str, int], EmbeddedChunk] = {}

    def upsert(self, embedded: Sequence[EmbeddedChunk]) -> None:
        for item in embedded:
            self.records[record_key(item.chunk)] = item

    def search(
        self,
        query: str,
        limit: int,
        *,
        metadata_filters: Mapping[str, str] | None = None,
    ) -> Sequence[ScoredChunk]:
        if limit <= 0 or not self.records:
            return ()
        filters = metadata_filters or {}
        query_tokens = {token.lower() for token in query.split() if token}
        scored: list[ScoredChunk] = []
        for item in self.records.values():
            if filters and not _matches_extra_filters(item.chunk, filters):
                continue
            content_tokens = {
                token.lower() for token in item.chunk.content.split() if token
            }
            score = float(len(query_tokens & content_tokens))
            scored.append(ScoredChunk(chunk=item.chunk, score=score))
        scored.sort(key=lambda hit: hit.score, reverse=True)
        return tuple(scored[:limit])

    def update_source_metadata(
        self, reference: SourceReference, metadata: SourceMetadata
    ) -> int:
        return _replace_source_metadata(self.records, reference, metadata)

    def delete_source(self, reference: SourceReference) -> None:
        scope = (str(reference.source_type), reference.source_id)
        for key in [key for key in self.records if key[:2] == scope]:
            del self.records[key]
