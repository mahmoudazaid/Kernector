"""Ingest normalized knowledge sources into the vector store through ports."""

from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import replace
import logging

from application.chunking import chunk_document
from application.contracts import IngestRequest, IngestResponse
from application.errors import ApplicationValidationError
from application.observability import log_operation
from application.progress.reporting import report_stage
from domain.citations.provenance import (
    AcceptedLocationProvenance,
    RejectedLocationProvenance,
    accept_location_provenance,
)
from domain.knowledge import (
    DocumentChunk,
    EmbeddedChunk,
    SourceDocument,
    SourceReference,
    Vector,
    chunk_content_sha256,
)
from domain.ports import EmbeddingModel, VectorStore

logger = logging.getLogger(__name__)


class DuplicateSourceReferenceError(ApplicationValidationError):
    """Two documents in one ingest request claimed the same source reference.

    The reference is caller-supplied, so it rides on the exception rather than
    in the message.

    Attributes:
        source_type (str): Source type of the repeated reference.
        source_id (str): Caller-supplied identifier of the repeated reference.
    """

    def __init__(self, *, reference: SourceReference) -> None:
        super().__init__(
            "duplicate source reference in one request; each source may "
            "appear at most once"
        )
        self.source_type = reference.source_type
        self.source_id = reference.source_id


class IngestFailure(RuntimeError):
    """Ingest failed, with an explicit signal about vector-store mutation.

    Attributes:
        vector_mutation_started (bool): True when ``delete_source`` or ``upsert``
            may have run for this request, so callers must not restore a prior
            ready catalog row blindly.
    """

    def __init__(
        self,
        message: str,
        *,
        vector_mutation_started: bool,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.vector_mutation_started = vector_mutation_started
        self.__cause__ = cause


class IngestKnowledge:
    """Turns `SourceDocument` inputs into embedded chunks the store holds.

    Accepts ports and primitive settings only: the application layer must not
    import `infrastructure` or its configuration dataclasses.
    """

    def __init__(
        self,
        embedding_model: EmbeddingModel,
        vector_store: VectorStore,
        *,
        chunk_size: int,
        chunk_overlap: int,
        embedding_profile: str,
        reuse_embedding_profiles: Sequence[str] = (),
    ) -> None:
        self._embedding_model = embedding_model
        self._vector_store = vector_store
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap
        self._embedding_profile = embedding_profile
        # Alternate digests for the same endpoint (e.g. null ↔ default base_url).
        self._reuse_embedding_profiles = tuple(
            profile
            for profile in dict.fromkeys(
                (embedding_profile, *reuse_embedding_profiles)
            )
            if isinstance(profile, str) and profile.strip() and profile != embedding_profile
        )

    def execute(self, request: IngestRequest) -> IngestResponse:
        """Chunk, embed, and store every document in `request`.

        Every source is chunked, embedded, and validated before the first
        deletion, so an embedding or validation failure cannot leave a source
        deleted and unreplaced. The per-source delete/upsert pair itself is not
        atomic: the vector index is derived, rebuildable data, and a later
        successful re-ingest repairs a partial storage failure.

        Args:
            request: The sources to ingest. Its own contract has already
                validated the collections by the time it arrives here.

        Returns:
            The accepted source identifiers and the total chunks stored.

        Raises:
            ApplicationValidationError: Duplicate source references, an embedding
                result whose length disagrees with the chunk count, or — propagated
                from `chunk_document` — an invalid document or chunk setting.
            IngestFailure: Embedding or vector-store failure, annotated with
                whether vector mutation may have started.
        """
        try:
            response = self._execute(request)
        except DuplicateSourceReferenceError as error:
            log_operation(
                logger,
                operation="ingest",
                outcome="error",
                level=logging.ERROR,
                error_type=type(error).__name__,
                source_id=error.source_id,
                source_type=error.source_type,
            )
            raise
        except ApplicationValidationError:
            raise
        except Exception as error:
            log_operation(
                logger,
                operation="ingest",
                outcome="error",
                level=logging.ERROR,
                error_type=type(error).__name__,
                source_count=len(request.documents),
            )
            raise
        log_operation(
            logger,
            operation="ingest",
            outcome="success",
            source_count=len(response.accepted_ids),
            chunk_count=response.chunk_count,
            chunks_embedded=response.chunks_embedded,
            chunks_reused=response.chunks_reused,
            source_type=_source_types(request.documents),
        )
        return response

    def _execute(self, request: IngestRequest) -> IngestResponse:
        _reject_duplicate_references(request.documents)
        profile = self._embedding_profile
        if not isinstance(profile, str) or not profile.strip():
            raise ApplicationValidationError(
                "embedding_profile must be a non-empty string"
            )
        documents = tuple(
            _normalize_document_provenance(document)
            for document in request.documents
        )
        report_stage("chunking")
        try:
            chunks_by_document = tuple(
                self._chunk(document) for document in documents
            )
            all_chunks = tuple(
                chunk for chunks in chunks_by_document for chunk in chunks
            )
            digests = tuple(chunk_content_sha256(chunk.content) for chunk in all_chunks)
            text_by_hash = _first_text_by_hash(all_chunks, digests)
            vectors_by_hash, embedded_hashes = self._resolve_vectors(
                digests, text_by_hash, profile
            )
            embedded = tuple(
                EmbeddedChunk(
                    chunk=chunk,
                    vector=vectors_by_hash[digest],
                    embedding_profile=profile,
                )
                for chunk, digest in zip(all_chunks, digests, strict=True)
            )
            _validate_vector_set(embedded)
        except ApplicationValidationError:
            raise
        except Exception as error:
            raise IngestFailure(
                str(error),
                vector_mutation_started=False,
                cause=error,
            ) from error
        report_stage("indexing")
        try:
            for document, records in zip(
                documents,
                _regroup(embedded, chunks_by_document),
                strict=True,
            ):
                self._vector_store.delete_source(document.reference)
                self._vector_store.upsert(records)
        except Exception as error:
            raise IngestFailure(
                str(error),
                vector_mutation_started=True,
                cause=error,
            ) from error
        chunk_count = len(embedded)
        chunks_embedded = len(embedded_hashes)
        return IngestResponse(
            accepted_ids=[document.source_id for document in documents],
            chunk_count=chunk_count,
            chunks_embedded=chunks_embedded,
            chunks_reused=chunk_count - chunks_embedded,
        )

    def _resolve_vectors(
        self,
        digests: Sequence[str],
        text_by_hash: Mapping[str, str],
        profile: str,
    ) -> tuple[dict[str, Vector], set[str]]:
        """Look up or embed vectors for every unique hash (F1 before mutation)."""
        unique_hashes = list(dict.fromkeys(digests))
        cached = self._lookup_cached(unique_hashes, profile)
        vectors_by_hash: dict[str, Vector] = dict(cached)
        embedded_hashes: set[str] = set()

        misses = [digest for digest in unique_hashes if digest not in vectors_by_hash]
        if misses:
            self._embed_hashes(misses, text_by_hash, vectors_by_hash, embedded_hashes)

        expected_dim = _dimension_from_fresh(vectors_by_hash, embedded_hashes)
        if expected_dim is None:
            dims = {len(vector) for vector in vectors_by_hash.values()}
            if len(dims) > 1:
                # Cache-only vectors conflict and nothing fresh set the dimension.
                self._embed_hashes(
                    list(vectors_by_hash),
                    text_by_hash,
                    vectors_by_hash,
                    embedded_hashes,
                )
            return vectors_by_hash, embedded_hashes
        mismatched = [
            digest
            for digest, vector in vectors_by_hash.items()
            if len(vector) != expected_dim
        ]
        if mismatched:
            self._embed_hashes(
                mismatched, text_by_hash, vectors_by_hash, embedded_hashes
            )
        return vectors_by_hash, embedded_hashes

    def _lookup_cached(
        self, unique_hashes: Sequence[str], profile: str
    ) -> Mapping[str, Vector]:
        found: dict[str, Vector] = {}
        remaining = list(unique_hashes)
        for candidate in (profile, *self._reuse_embedding_profiles):
            if not remaining:
                break
            try:
                hits = self._vector_store.find_embeddings(remaining, candidate)
            except Exception as error:
                log_operation(
                    logger,
                    operation="ingest",
                    outcome="embedding_reuse_unavailable",
                    level=logging.WARNING,
                    error_type=type(error).__name__,
                )
                return found
            found.update(hits)
            remaining = [digest for digest in remaining if digest not in found]
        return found

    def _embed_hashes(
        self,
        digests: Sequence[str],
        text_by_hash: Mapping[str, str],
        vectors_by_hash: MutableMapping[str, Vector],
        embedded_hashes: set[str],
    ) -> None:
        if not digests:
            return
        report_stage("embedding")
        ordered = list(dict.fromkeys(digests))
        texts = [text_by_hash[digest] for digest in ordered]
        vectors = self._embedding_model.embed_documents(texts)
        if len(vectors) != len(ordered):
            raise ApplicationValidationError(
                f"embedding returned {len(vectors)} vector(s) for "
                f"{len(ordered)} chunk text(s)"
            )
        for digest, vector in zip(ordered, vectors, strict=True):
            vectors_by_hash[digest] = vector
            embedded_hashes.add(digest)

    def _chunk(self, document: SourceDocument) -> tuple[DocumentChunk, ...]:
        """Apply this instance's chunk settings to one document."""
        return chunk_document(
            document,
            chunk_size=self._chunk_size,
            chunk_overlap=self._chunk_overlap,
        )


def _first_text_by_hash(
    chunks: Sequence[DocumentChunk], digests: Sequence[str]
) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for chunk, digest in zip(chunks, digests, strict=True):
        mapping.setdefault(digest, chunk.content)
    return mapping


def _dimension_from_fresh(
    vectors_by_hash: Mapping[str, Vector], embedded_hashes: set[str]
) -> int | None:
    for digest in embedded_hashes:
        vector = vectors_by_hash.get(digest)
        if vector is not None:
            return len(vector)
    return None


def _validate_vector_set(embedded: Sequence[EmbeddedChunk]) -> None:
    if not embedded:
        return
    dimension = len(embedded[0].vector)
    for item in embedded[1:]:
        if len(item.vector) != dimension:
            raise ApplicationValidationError(
                f"embedding vectors disagree on dimension: "
                f"{len(item.vector)} != {dimension}"
            )


def _source_types(documents: Sequence[SourceDocument]) -> str | None:
    """Sorted unique source_type values from documents, or ``None`` when empty."""
    types = sorted({document.reference.source_type for document in documents})
    if not types:
        return None
    return ",".join(types)


def _regroup(
    embedded: Sequence[EmbeddedChunk],
    chunks_by_document: Sequence[Sequence[DocumentChunk]],
) -> tuple[tuple[EmbeddedChunk, ...], ...]:
    """Split the flat embedded batch back into one group per document.

    The batch is flat while it is embedded and validated, so every vector is in
    hand before anything is deleted. The groups exist because deletion is
    scoped to a single source: each source's replacement must be upserted
    immediately after its own old records are removed.
    """
    groups: list[tuple[EmbeddedChunk, ...]] = []
    position = 0
    for chunks in chunks_by_document:
        groups.append(tuple(embedded[position : position + len(chunks)]))
        position += len(chunks)
    return tuple(groups)


def _safe_source_log_fields(document: SourceDocument) -> dict[str, str]:
    """Return source_id / source_type only when they pass non-blank text rules."""
    fields: dict[str, str] = {}
    source_id = document.source_id
    if isinstance(source_id, str) and source_id.strip():
        fields["source_id"] = source_id
    source_type = document.reference.source_type
    if isinstance(source_type, str) and source_type.strip():
        fields["source_type"] = source_type
    return fields


def _normalize_document_provenance(document: SourceDocument) -> SourceDocument:
    """Soft-validate provenance; rebuild with Accepted form or absent.

    Rejected / empty → ``location_provenance=None``. Accepted non-empty →
    immutable ``AcceptedLocationProvenance`` so later steps never re-enter the
    raw producer (ADR 0020 D3 / #698).
    """
    result = accept_location_provenance(
        document.content, document.location_provenance
    )
    if isinstance(result, RejectedLocationProvenance):
        log_operation(
            logger,
            operation="ingest_location_provenance",
            outcome="rejected",
            level=logging.WARNING,
            reason=result.reason.value,
            **_safe_source_log_fields(document),
        )
        return replace(document, location_provenance=None)
    if isinstance(result, AcceptedLocationProvenance) and result.is_empty:
        if document.location_provenance is None:
            return document
        return replace(document, location_provenance=None)
    return replace(document, location_provenance=result)


def _reject_duplicate_references(documents: Sequence[SourceDocument]) -> None:
    """Refuse two inputs that claim the same complete `SourceReference`.

    Load-bearing, not defensive. Deletion is scoped per source, so two inputs
    sharing a reference would make the second iteration's `delete_source` wipe
    the chunks the first iteration had just upserted. The store's own
    duplicate-identity guard cannot see it, because the two sources arrive in
    separate `upsert` batches.

    Raises:
        DuplicateSourceReferenceError: If any reference appears more than once.
    """
    seen: set[SourceReference] = set()
    for document in documents:
        reference = document.reference
        if reference in seen:
            raise DuplicateSourceReferenceError(reference=reference)
        seen.add(reference)
