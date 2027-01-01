"""Retrieve ranked knowledge chunks through embedding and vector-store ports."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from application.artifact.lookup import ArtifactLookupMatch, LookupArtifacts
from application.contracts import RetrieveRequest, RetrieveResponse
from application.errors import ApplicationValidationError
from application.hybrid_fusion import fuse_hybrid_scores, normalize_scores
from domain.artifact.models import ArtifactDescriptor
from domain.knowledge import DocumentChunk, ScoredChunk, SourceMetadata, SourceReference
from domain.ports import EmbeddingModel, LexicalIndex, VectorStore

_HYBRID_CANDIDATE_MULTIPLIER = 2
_EXACT_HIT_SCORE = 1.0
_EXACT_PIN_STUB_FLAG = "exact_pin_stub"

ProjectIdsForSource = Callable[[SourceReference], tuple[str, ...]]
DescriptorForSource = Callable[[SourceReference], ArtifactDescriptor | None]


@dataclass(frozen=True, slots=True)
class RawRetrieveCandidates:
    """Authorized exact / vector / lexical channel hits before fusion (#497).

    Used by single-workspace ``execute`` and by the cross-workspace orchestrator.
    Channel scores are pre-normalization; fusion happens once after pooling.
    """

    exact: tuple[ScoredChunk, ...]
    vector: tuple[ScoredChunk, ...]
    lexical: tuple[ScoredChunk, ...]
    workspace_id: str


def _chunk_key(chunk: ScoredChunk) -> tuple[str, str, int]:
    reference = chunk.chunk.reference
    return (str(reference.source_type), reference.source_id, chunk.chunk.index)


def _source_key(reference: SourceReference) -> tuple[str, str]:
    return (str(reference.source_type), reference.source_id)


def _is_exact_pin_stub(hit: ScoredChunk) -> bool:
    return hit.chunk.metadata.extra.get(_EXACT_PIN_STUB_FLAG) == "1"


def _identifier_keys(request: RetrieveRequest) -> frozenset[str]:
    """Return stripped identifier keys from *request*."""
    return frozenset(
        key.strip()
        for key in request.identifiers
        if isinstance(key, str) and key.strip()
    )


def _descriptor_matches_lookup_key(
    descriptor: ArtifactDescriptor, key: str
) -> bool:
    """True when *descriptor* claims *key* via external keys or parts."""
    if key in descriptor.external_keys:
        return True
    for part in descriptor.parts:
        if part.part_key == key:
            return True
        if part.operation_id is not None and part.operation_id == key:
            return True
    return False


def lookup_keys_for_request(request: RetrieveRequest) -> tuple[str, ...]:
    """Return identifier and query-token lookup keys for *request*.

    Args:
        request (RetrieveRequest): Retrieval request.

    Returns:
        tuple[str, ...]: Ordered unique lookup keys.
    """
    keys = list(request.identifiers)
    if request.query:
        for token in request.query.replace(",", " ").split():
            stripped = token.strip()
            if stripped and stripped not in keys:
                keys.append(stripped)
    return tuple(keys)


def identifier_keys_for_request(request: RetrieveRequest) -> frozenset[str]:
    """Return stripped identifier keys from *request*.

    Args:
        request (RetrieveRequest): Retrieval request.

    Returns:
        frozenset[str]: Identifier keys.
    """
    return _identifier_keys(request)


def _part_claim_keys(descriptor: ArtifactDescriptor) -> frozenset[str]:
    """Return part keys and operation ids that claim uniqueness.

    Args:
        descriptor (ArtifactDescriptor): Artifact descriptor.

    Returns:
        frozenset[str]: Claim keys present on *descriptor*.
    """
    claims: set[str] = set()
    for part in descriptor.parts:
        if part.part_key:
            claims.add(part.part_key)
        if part.operation_id:
            claims.add(part.operation_id)
    return frozenset(claims)


def _lookup_only_aliases(descriptor: ArtifactDescriptor) -> frozenset[str]:
    """Return lookup-only aliases that are not uniqueness claims.

    Args:
        descriptor (ArtifactDescriptor): Artifact descriptor.

    Returns:
        frozenset[str]: Lookup-only keys, excluding keys also claimed as parts.
    """
    claims = _part_claim_keys(descriptor)
    return frozenset(
        key for key in descriptor.lookup_only_keys if key not in claims
    )


def _pinnable_descriptors(
    descriptors: Sequence[ArtifactDescriptor],
    keys: Sequence[str],
    identifier_keys: frozenset[str],
) -> frozenset[tuple[str, str]]:
    """Return source identities that should seed exact pins.

    Identifier hits always pin. Query tokens that match a uniqueness-claim key
    (issue keys, operation ids, ``METHOD /path``) pin every match. Lookup-only
    filename and path aliases pin only when the alias is unique among distinct
    ``(source_type, source_id)`` identities. Copies of the same identity in
    more than one workspace count as one match.

    Args:
        descriptors (Sequence[ArtifactDescriptor]): Authorized exact matches.
        keys (Sequence[str]): Lookup keys used for this request.
        identifier_keys (frozenset[str]): Keys supplied as identifiers.

    Returns:
        frozenset[tuple[str, str]]: Pinned ``(source_type, source_id)`` keys.
    """
    lookup_only_counts = {
        key: len(
            {
                _source_key(descriptor.reference)
                for descriptor in descriptors
                if key in _lookup_only_aliases(descriptor)
                and _descriptor_matches_lookup_key(descriptor, key)
            }
        )
        for key in keys
    }
    pinned: set[tuple[str, str]] = set()
    for descriptor in descriptors:
        matching_keys = [
            key
            for key in keys
            if _descriptor_matches_lookup_key(descriptor, key)
        ]
        identity = _source_key(descriptor.reference)
        if any(key in identifier_keys for key in matching_keys):
            pinned.add(identity)
            continue
        aliases = _lookup_only_aliases(descriptor)
        if any(key not in aliases for key in matching_keys):
            pinned.add(identity)
            continue
        if any(
            lookup_only_counts.get(key, 0) == 1
            for key in matching_keys
            if key in aliases
        ):
            pinned.add(identity)
    return frozenset(pinned)


def _pinnable_exact_matches(
    matches: Sequence[ArtifactLookupMatch],
    keys: Sequence[str],
    identifier_keys: frozenset[str],
) -> tuple[ArtifactLookupMatch, ...]:
    """Keep exact matches that should seed pins for this request.

    Args:
        matches (Sequence[ArtifactLookupMatch]): Lookup matches for *keys*.
        keys (Sequence[str]): Lookup keys used for this request.
        identifier_keys (frozenset[str]): Keys supplied as identifiers.

    Returns:
        tuple[ArtifactLookupMatch, ...]: Matches that should seed exact pins.
    """
    pinned = _pinnable_descriptors(
        tuple(match.descriptor for match in matches),
        keys,
        identifier_keys,
    )
    return tuple(
        match
        for match in matches
        if _source_key(match.descriptor.reference) in pinned
    )


def pin_authorized_exact_hits(
    hits: Sequence[tuple[ScoredChunk, ArtifactDescriptor]],
    request: RetrieveRequest,
) -> tuple[ScoredChunk, ...]:
    """Pin authorized exact hits after pooling across workspaces.

    Args:
        hits (Sequence[tuple[ScoredChunk, ArtifactDescriptor]]): ACL-filtered
            exact hits paired with their descriptors.
        request (RetrieveRequest): Rewritten retrieval request.

    Returns:
        tuple[ScoredChunk, ...]: Hits that should seed exact pins, in input
            order.
    """
    keys = lookup_keys_for_request(request)
    if not keys:
        return tuple(hit for hit, _descriptor in hits)
    pinned = _pinnable_descriptors(
        tuple(descriptor for _hit, descriptor in hits),
        keys,
        _identifier_keys(request),
    )
    return tuple(
        hit
        for hit, descriptor in hits
        if _source_key(descriptor.reference) in pinned
    )


def _pinned_only_via_lookup_only_alias(
    descriptor: ArtifactDescriptor,
    keys: Sequence[str],
    identifier_keys: frozenset[str],
) -> bool:
    """True when *descriptor* matched only lookup-only aliases in query text.

    Identifier keys and uniqueness-claim keys (issue keys, operation ids,
    ``METHOD /path``) are not lookup-only pins.

    Args:
        descriptor (ArtifactDescriptor): Pinned exact-hit descriptor.
        keys (Sequence[str]): Lookup keys used for this request.
        identifier_keys (frozenset[str]): Keys supplied as identifiers.

    Returns:
        bool: Whether every matching key is a lookup-only alias.
    """
    matching_keys = [
        key
        for key in keys
        if _descriptor_matches_lookup_key(descriptor, key)
    ]
    if not matching_keys:
        return False
    if any(key in identifier_keys for key in matching_keys):
        return False
    aliases = _lookup_only_aliases(descriptor)
    return all(key in aliases for key in matching_keys)


def collapse_lookup_only_exact_copies(
    hits: Sequence[tuple[ScoredChunk, ArtifactDescriptor]],
    request: RetrieveRequest,
) -> tuple[ScoredChunk, ...]:
    """Collapse copies of one identity only when pinned by a lookup-only alias.

    Issue keys, operation ids, and explicit identifiers keep one hit per
    workspace. Unique filename or path aliases still collapse copies so they
    do not fill every retrieval slot.

    Args:
        hits (Sequence[tuple[ScoredChunk, ArtifactDescriptor]]): Pinned exact
            hits paired with their descriptors, in input order.
        request (RetrieveRequest): Rewritten retrieval request.

    Returns:
        tuple[ScoredChunk, ...]: Hits after collapsing lookup-only alias
            copies, in input order.
    """
    keys = lookup_keys_for_request(request)
    identifier_keys = _identifier_keys(request)
    if not keys:
        return tuple(hit for hit, _descriptor in hits)
    kept: list[ScoredChunk] = []
    seen_lookup_only: set[tuple[str, str]] = set()
    for hit, descriptor in hits:
        if _pinned_only_via_lookup_only_alias(
            descriptor, keys, identifier_keys
        ):
            identity = _source_key(descriptor.reference)
            if identity in seen_lookup_only:
                continue
            seen_lookup_only.add(identity)
        kept.append(hit)
    return tuple(kept)


def _candidate_limit(retrieval_limit: int) -> int:
    return max(retrieval_limit, retrieval_limit * _HYBRID_CANDIDATE_MULTIPLIER)


def _normalized_hits(hits: Sequence[ScoredChunk]) -> tuple[ScoredChunk, ...]:
    if not hits:
        return ()
    norms = normalize_scores([float(hit.score) for hit in hits])
    ranked = sorted(
        (
            (_chunk_key(hit), ScoredChunk(chunk=hit.chunk, score=score))
            for hit, score in zip(hits, norms, strict=True)
        ),
        key=lambda pair: (-pair[1].score, pair[0]),
    )
    return tuple(hit for _, hit in ranked)


class RetrieveKnowledge:
    """Embeds a query and searches the vector store with optional metadata filters.

    Accepts ports only: the application layer must not import `infrastructure`.
    When ``artifact_lookup`` is provided, exact identifier hits are resolved
    independently and merged ahead of hybrid/vector hits. Optional
    ``project_ids_for`` / ``descriptor_for`` filter both paths by confirmed
    project membership and artifact contexts before the final limit.
    """

    def __init__(
        self,
        embedding_model: EmbeddingModel | None,
        vector_store: VectorStore | None,
        *,
        max_input_length: int,
        hybrid_enabled: bool = False,
        lexical_index: LexicalIndex | None = None,
        hybrid_alpha: float = 0.5,
        vector_score_floor: float | None = None,
        artifact_lookup: LookupArtifacts | None = None,
        project_ids_for: ProjectIdsForSource | None = None,
        descriptor_for: DescriptorForSource | None = None,
        pre_retrieve: Callable[[], None] | None = None,
        verify_hit_sources: Callable[[Sequence[SourceReference]], None]
        | None = None,
    ) -> None:
        if not isinstance(hybrid_alpha, (int, float)) or isinstance(
            hybrid_alpha, bool
        ):
            raise ApplicationValidationError(
                f"hybrid_alpha must be a number in [0, 1], "
                f"got {type(hybrid_alpha).__name__}"
            )
        if hybrid_alpha < 0 or hybrid_alpha > 1:
            raise ApplicationValidationError(
                f"hybrid_alpha must be in [0, 1], got {hybrid_alpha}"
            )
        if vector_score_floor is not None and (
            not isinstance(vector_score_floor, (int, float))
            or isinstance(vector_score_floor, bool)
        ):
            raise ApplicationValidationError(
                "vector_score_floor must be a number or None, "
                f"got {type(vector_score_floor).__name__}"
            )
        alpha = float(hybrid_alpha)
        needs_vector = (not hybrid_enabled) or alpha < 1.0
        needs_lexical = hybrid_enabled and alpha > 0.0
        if needs_vector and embedding_model is None:
            raise ApplicationValidationError(
                "embedding_model is required when hybrid is disabled "
                "or hybrid_alpha is less than 1"
            )
        if needs_vector and vector_store is None:
            raise ApplicationValidationError(
                "vector_store is required when hybrid is disabled "
                "or hybrid_alpha is less than 1"
            )
        if needs_lexical and lexical_index is None:
            raise ApplicationValidationError(
                "lexical_index is required when hybrid_enabled is true "
                "and hybrid_alpha is greater than 0"
            )
        self._embedding_model = embedding_model
        self._vector_store = vector_store
        self._max_input_length = max_input_length
        self._hybrid_enabled = hybrid_enabled
        self._lexical_index = lexical_index
        self._hybrid_alpha = alpha
        self._vector_score_floor = (
            None if vector_score_floor is None else float(vector_score_floor)
        )
        self._artifact_lookup = artifact_lookup
        self._project_ids_for = project_ids_for
        self._descriptor_for = descriptor_for
        self._pre_retrieve = pre_retrieve
        self._verify_hit_sources = verify_hit_sources

    @property
    def project_ids_for(self) -> ProjectIdsForSource | None:
        """Project-id resolver for ACL filtering (#497); ``None`` = fail-closed."""
        return self._project_ids_for

    @property
    def descriptor_for(self) -> DescriptorForSource | None:
        """Descriptor resolver for pooled exact pinning; ``None`` if unset."""
        return self._descriptor_for

    def execute(self, request: RetrieveRequest) -> RetrieveResponse:
        """Return ranked chunks, with exact identifier hits merged first."""
        if self._pre_retrieve is not None:
            self._pre_retrieve()
        if len(request.query) > self._max_input_length:
            raise ApplicationValidationError(
                f"query must be at most {self._max_input_length} characters, "
                f"got {len(request.query)}"
            )
        exact = self._exact_hits(request, pin=True)
        if not request.query:
            hits = exact[: request.retrieval_limit]
            self.assert_hit_sources_consistent(hits)
            return RetrieveResponse(hits=hits)
        hybrid = self._semantic_hits(request)
        hits = self._merge(exact, hybrid, request.retrieval_limit)
        self.assert_hit_sources_consistent(hits)
        return RetrieveResponse(hits=hits)

    def assert_hit_sources_consistent(self, hits: Sequence[ScoredChunk]) -> None:
        """Fail closed only for sources present in *hits* (#574).

        Cross-workspace Chat/MCP must call this after ACL filtering — not on
        raw over-fetch candidates that may include unreadable projects.
        """
        if self._verify_hit_sources is None or not hits:
            return
        refs: list[SourceReference] = []
        seen: set[tuple[str, str]] = set()
        for hit in hits:
            reference = hit.chunk.reference
            key = _source_key(reference)
            if key in seen:
                continue
            seen.add(key)
            refs.append(reference)
        self._verify_hit_sources(refs)

    def raw_retrieve_candidates(
        self,
        request: RetrieveRequest,
        *,
        workspace_id: str,
    ) -> RawRetrieveCandidates:
        """Return pre-fusion channel hits for *workspace_id* (#497).

        Runs the same pre-retrieve / length guards as ``execute``. Exact hits
        and raw vector/lexical channels are returned without hybrid fusion,
        project/context filtering, or out-of-sync checks so the orchestrator
        can ACL-filter then fuse once across workspaces. Consistency is
        asserted on the filtered hits the caller returns (#574).
        """
        if self._pre_retrieve is not None:
            self._pre_retrieve()
        if len(request.query) > self._max_input_length:
            raise ApplicationValidationError(
                f"query must be at most {self._max_input_length} characters, "
                f"got {len(request.query)}"
            )
        exact = self._exact_hits(request, pin=False)
        if not request.query:
            return RawRetrieveCandidates(
                exact=exact,
                vector=(),
                lexical=(),
                workspace_id=workspace_id,
            )
        vector, lexical = self._raw_semantic_channels(request)
        return RawRetrieveCandidates(
            exact=exact,
            vector=vector,
            lexical=lexical,
            workspace_id=workspace_id,
        )

    def _raw_semantic_channels(
        self, request: RetrieveRequest
    ) -> tuple[tuple[ScoredChunk, ...], tuple[ScoredChunk, ...]]:
        """Return (vector, lexical) channel hits before fusion or ACL filter."""
        over_fetch = request.retrieval_limit
        if request.project_id is not None or request.contexts:
            over_fetch = _candidate_limit(request.retrieval_limit) * 4
        widened = RetrieveRequest(
            query=request.query,
            retrieval_limit=over_fetch,
            metadata_filters=request.metadata_filters,
            project_id=request.project_id,
            contexts=request.contexts,
            identifiers=(),
        )
        if not self._hybrid_enabled:
            return (self._vector_search(widened), ())
        if self._hybrid_alpha == 0.0:
            return (
                self._eligible_vector_hits(self._vector_search(widened)),
                (),
            )
        if self._hybrid_alpha == 1.0:
            return (
                (),
                self._lexical_search(widened, limit=widened.retrieval_limit),
            )
        candidate_limit = _candidate_limit(widened.retrieval_limit)
        vector = self._eligible_vector_hits(
            self._vector_search(widened, limit=candidate_limit)
        )
        lexical = self._lexical_search(widened, limit=candidate_limit)
        return (vector, lexical)

    def _exact_hits(
        self, request: RetrieveRequest, *, pin: bool
    ) -> tuple[ScoredChunk, ...]:
        if self._artifact_lookup is None:
            return ()
        keys = lookup_keys_for_request(request)
        if not keys:
            return ()
        matches = self._artifact_lookup.execute(
            keys,
            project_id=request.project_id,
            contexts=request.contexts,
        )
        if pin:
            matches = _pinnable_exact_matches(
                matches, keys, _identifier_keys(request)
            )
        hits: list[ScoredChunk] = []
        for match in matches:
            hits.extend(self._chunks_for_match(match.descriptor))
        return tuple(hits)

    def _chunks_for_match(
        self, descriptor: ArtifactDescriptor
    ) -> tuple[ScoredChunk, ...]:
        if self._vector_store is not None:
            page = self._vector_store.list_source_chunks(
                descriptor.reference, limit=1
            )
            if page.chunks:
                return (
                    ScoredChunk(chunk=page.chunks[0], score=_EXACT_HIT_SCORE),
                )
        # BM25-only / no store: title stub pins the source. Merge replaces it
        # when hybrid returns the real chunk at the same identity.
        title = descriptor.title or descriptor.reference.source_id
        chunk = DocumentChunk(
            metadata=SourceMetadata(
                descriptor.reference,
                title=descriptor.title,
                extra={
                    "artifact_kind": descriptor.kind,
                    _EXACT_PIN_STUB_FLAG: "1",
                },
            ),
            index=0,
            content=title,
        )
        return (ScoredChunk(chunk=chunk, score=_EXACT_HIT_SCORE),)

    def _semantic_hits(self, request: RetrieveRequest) -> tuple[ScoredChunk, ...]:
        # Single-workspace: fuse/normalize channels then filter (existing semantics).
        vector, lexical = self._raw_semantic_channels(request)
        over_fetch = request.retrieval_limit
        if request.project_id is not None or request.contexts:
            over_fetch = _candidate_limit(request.retrieval_limit) * 4
        if not self._hybrid_enabled:
            hits = vector
        elif self._hybrid_alpha == 0.0:
            hits = _normalized_hits(vector)
        elif self._hybrid_alpha == 1.0:
            hits = _normalized_hits(lexical)
        else:
            hits = self._fuse_channels(vector, lexical, over_fetch)
        return self._filter_hits(hits, request)

    def _fuse_channels(
        self,
        vector: Sequence[ScoredChunk],
        lexical: Sequence[ScoredChunk],
        limit: int,
    ) -> tuple[ScoredChunk, ...]:
        """Fuse pre-fetched vector and lexical channels (shared by execute)."""
        chunks: dict[tuple[str, str, int], ScoredChunk] = {}
        vector_scores: dict[tuple[str, str, int], float] = {}
        bm25_scores: dict[tuple[str, str, int], float] = {}
        for hit in vector:
            key = _chunk_key(hit)
            chunks[key] = hit
            vector_scores[key] = float(hit.score)
        for hit in lexical:
            key = _chunk_key(hit)
            chunks[key] = hit
            bm25_scores[key] = float(hit.score)
        if not chunks:
            return ()
        keys = list(chunks.keys())
        fused = fuse_hybrid_scores(
            bm25_scores=[bm25_scores.get(key) for key in keys],
            vector_scores=[vector_scores.get(key) for key in keys],
            alpha=self._hybrid_alpha,
        )
        ranked = sorted(
            zip(keys, fused, strict=True),
            key=lambda pair: (-pair[1], pair[0]),
        )
        return tuple(
            ScoredChunk(chunk=chunks[key].chunk, score=score)
            for key, score in ranked[:limit]
        )

    def _filter_hits(
        self, hits: Sequence[ScoredChunk], request: RetrieveRequest
    ) -> tuple[ScoredChunk, ...]:
        filtered: list[ScoredChunk] = []
        for hit in hits:
            reference = hit.chunk.reference
            if request.project_id is not None:
                if self._project_ids_for is None:
                    continue
                if request.project_id not in self._project_ids_for(reference):
                    continue
            if request.contexts:
                if self._descriptor_for is None:
                    continue
                descriptor = self._descriptor_for(reference)
                if descriptor is None:
                    continue
                assigned = {item.context for item in descriptor.contexts}
                if assigned.isdisjoint(request.contexts):
                    continue
            filtered.append(hit)
        return tuple(filtered)

    def _merge(
        self,
        exact: Sequence[ScoredChunk],
        hybrid: Sequence[ScoredChunk],
        limit: int,
    ) -> tuple[ScoredChunk, ...]:
        """Pin exact identifier hits first; keep hybrid evidence for those sources.

        Exact hits seed the result (one pin per source). Hybrid hits then fill
        remaining slots by chunk identity so naming an identifier does not drop
        that source's ranked answer chunks. A title-only exact stub at the same
        chunk identity is replaced by the real hybrid body (BM25-only mode).
        """
        merged: list[ScoredChunk] = []
        pinned_sources: set[tuple[str, str]] = set()
        seen_chunks: set[tuple[str, str, int]] = set()
        stub_at: dict[tuple[str, str, int], int] = {}
        for hit in exact:
            source = _source_key(hit.chunk.reference)
            if source in pinned_sources:
                continue
            pinned_sources.add(source)
            key = _chunk_key(hit)
            seen_chunks.add(key)
            if _is_exact_pin_stub(hit):
                stub_at[key] = len(merged)
            merged.append(hit)
            if len(merged) >= limit:
                return tuple(merged)
        for hit in hybrid:
            key = _chunk_key(hit)
            stub_index = stub_at.pop(key, None)
            if stub_index is not None:
                merged[stub_index] = ScoredChunk(
                    chunk=hit.chunk, score=merged[stub_index].score
                )
                continue
            if key in seen_chunks:
                continue
            seen_chunks.add(key)
            merged.append(hit)
            if len(merged) >= limit:
                break
        return tuple(merged)

    def _eligible_vector_hits(
        self, hits: Sequence[ScoredChunk]
    ) -> tuple[ScoredChunk, ...]:
        floor = self._vector_score_floor
        if floor is None:
            return tuple(hits)
        return tuple(hit for hit in hits if hit.score >= floor)

    def _vector_search(
        self, request: RetrieveRequest, *, limit: int | None = None
    ) -> tuple[ScoredChunk, ...]:
        assert self._embedding_model is not None
        assert self._vector_store is not None
        vector = self._embedding_model.embed_query(request.query)
        return tuple(
            self._vector_store.search(
                vector,
                request.retrieval_limit if limit is None else limit,
                metadata_filters=request.metadata_filters,
            )
        )

    def _lexical_search(
        self, request: RetrieveRequest, *, limit: int | None = None
    ) -> tuple[ScoredChunk, ...]:
        assert self._lexical_index is not None
        return tuple(
            self._lexical_index.search(
                request.query,
                request.retrieval_limit if limit is None else limit,
                metadata_filters=request.metadata_filters,
            )
        )

    def _fuse_search(self, request: RetrieveRequest) -> tuple[ScoredChunk, ...]:
        candidate_limit = _candidate_limit(request.retrieval_limit)
        vector_hits = self._eligible_vector_hits(
            self._vector_search(request, limit=candidate_limit)
        )
        lexical_hits = self._lexical_search(request, limit=candidate_limit)
        return self._fuse_channels(vector_hits, lexical_hits, request.retrieval_limit)
