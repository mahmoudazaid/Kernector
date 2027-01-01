"""Cross-workspace rewrite-once + bounded fan-out retrieve (#497)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

from application.contracts import RetrieveRequest, RewriteRetrieveResponse
from application.cross_workspace.eligibility import (
    EligibleWorkspace,
    PolicyFactory,
    filter_hits_by_readable_projects,
    list_eligible_workspaces,
)
from application.errors import ApplicationValidationError, InputRejectedError
from application.hybrid_fusion import fuse_hybrid_scores, normalize_scores
from application.input_safety import reject_unsafe_query
from application.observability import log_operation
from application.retrieve_knowledge import (
    RetrieveKnowledge,
    collapse_lookup_only_exact_copies,
    pin_authorized_exact_hits,
)
from application.rewrite_and_retrieve import QueryRewriteFailure
from application.sync.vector_store_consistency import VectorStoreOutOfSync
from domain.artifact.models import ArtifactDescriptor
from domain.auth.ports import MembershipStore
from domain.auth.principal import Principal
from domain.errors import ProviderError, QueryRewriterError
from domain.knowledge import DocumentChunk, ScoredChunk, SourceMetadata
from domain.ports import QueryRewriter

logger = logging.getLogger(__name__)

_WORKSPACE_ID_EXTRA = "workspace_id"
_EXACT_HIT_SCORE = 1.0
_EXACT_PIN_STUB_FLAG = "exact_pin_stub"

RetrieveFactory = Callable[[str], RetrieveKnowledge]


class CrossWorkspaceRetrievalError(ProviderError):
    """Eligible-workspace operational failure before generation (#497).

    Sanitized whole-request failure — never partial generation.
    """

    def __init__(
        self,
        message: str,
        *,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.__cause__ = cause


def _ws_chunk_key(
    hit: ScoredChunk, workspace_id: str
) -> tuple[str, str, str, int]:
    reference = hit.chunk.reference
    return (
        workspace_id,
        str(reference.source_type),
        reference.source_id,
        hit.chunk.index,
    )


def _ws_source_key(
    hit: ScoredChunk, workspace_id: str
) -> tuple[str, str, str]:
    reference = hit.chunk.reference
    return (workspace_id, str(reference.source_type), reference.source_id)


def _is_exact_pin_stub(hit: ScoredChunk) -> bool:
    return hit.chunk.metadata.extra.get(_EXACT_PIN_STUB_FLAG) == "1"


def stamp_workspace_id(hit: ScoredChunk, workspace_id: str) -> ScoredChunk:
    """Return a hit with ``workspace_id`` stamped into metadata.extra."""
    meta = hit.chunk.metadata
    extra = dict(meta.extra)
    extra[_WORKSPACE_ID_EXTRA] = workspace_id
    stamped = DocumentChunk(
        metadata=SourceMetadata(
            reference=meta.reference,
            title=meta.title,
            provider=meta.provider,
            content_format=meta.content_format,
            created_at=meta.created_at,
            updated_at=meta.updated_at,
            extra=extra,
        ),
        index=hit.chunk.index,
        content=hit.chunk.content,
    )
    return ScoredChunk(chunk=stamped, score=hit.score)


def workspace_id_from_hit(hit: ScoredChunk) -> str | None:
    """Read stamped workspace_id from metadata.extra, if present."""
    value = hit.chunk.metadata.extra.get(_WORKSPACE_ID_EXTRA)
    return value if value else None


def _normalized_hits(
    hits: Sequence[ScoredChunk],
) -> tuple[ScoredChunk, ...]:
    if not hits:
        return ()
    norms = normalize_scores([float(hit.score) for hit in hits])
    ranked = sorted(
        (
            (
                _ws_chunk_key(hit, workspace_id_from_hit(hit) or ""),
                ScoredChunk(chunk=hit.chunk, score=score),
            )
            for hit, score in zip(hits, norms, strict=True)
        ),
        key=lambda pair: (-pair[1].score, pair[0]),
    )
    return tuple(hit for _, hit in ranked)


def _fuse_pooled(
    vector: Sequence[ScoredChunk],
    lexical: Sequence[ScoredChunk],
    *,
    hybrid_alpha: float,
    limit: int,
) -> tuple[ScoredChunk, ...]:
    chunks: dict[tuple[str, str, str, int], ScoredChunk] = {}
    vector_scores: dict[tuple[str, str, str, int], float] = {}
    bm25_scores: dict[tuple[str, str, str, int], float] = {}
    for hit in vector:
        ws = workspace_id_from_hit(hit) or ""
        key = _ws_chunk_key(hit, ws)
        chunks[key] = hit
        vector_scores[key] = float(hit.score)
    for hit in lexical:
        ws = workspace_id_from_hit(hit) or ""
        key = _ws_chunk_key(hit, ws)
        chunks[key] = hit
        bm25_scores[key] = float(hit.score)
    if not chunks:
        return ()
    keys = list(chunks.keys())
    fused = fuse_hybrid_scores(
        bm25_scores=[bm25_scores.get(key) for key in keys],
        vector_scores=[vector_scores.get(key) for key in keys],
        alpha=hybrid_alpha,
    )
    ranked = sorted(
        zip(keys, fused, strict=True),
        key=lambda pair: (-pair[1], pair[0]),
    )
    return tuple(
        ScoredChunk(chunk=chunks[key].chunk, score=score)
        for key, score in ranked[:limit]
    )


def _merge_exact_hybrid(
    exact: Sequence[ScoredChunk],
    hybrid: Sequence[ScoredChunk],
    limit: int,
) -> tuple[ScoredChunk, ...]:
    """Pin exact hits first with workspace-aware identity keys."""
    merged: list[ScoredChunk] = []
    pinned_sources: set[tuple[str, str, str]] = set()
    seen_chunks: set[tuple[str, str, str, int]] = set()
    stub_at: dict[tuple[str, str, str, int], int] = {}
    for hit in exact:
        ws = workspace_id_from_hit(hit) or ""
        source = _ws_source_key(hit, ws)
        if source in pinned_sources:
            continue
        pinned_sources.add(source)
        key = _ws_chunk_key(hit, ws)
        seen_chunks.add(key)
        if _is_exact_pin_stub(hit):
            stub_at[key] = len(merged)
        merged.append(hit)
        if len(merged) >= limit:
            return tuple(merged)
    for hit in hybrid:
        ws = workspace_id_from_hit(hit) or ""
        key = _ws_chunk_key(hit, ws)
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


def _tie_break_sort(hits: Sequence[ScoredChunk]) -> tuple[ScoredChunk, ...]:
    """Deterministic order: score desc, then workspace/source/chunk identity."""
    return tuple(
        sorted(
            hits,
            key=lambda hit: (
                -float(hit.score),
                workspace_id_from_hit(hit) or "",
                str(hit.chunk.reference.source_type),
                hit.chunk.reference.source_id,
                hit.chunk.index,
            ),
        )
    )


class CrossWorkspaceRewriteAndRetrieve:
    """One rewrite, then bounded parallel raw retrieve across eligible workspaces.

    Pools ACL-filtered pre-normalization candidates, fuses once globally, and
    fails closed before generation on any eligible-workspace operational error.
    """

    def __init__(
        self,
        query_rewriter: QueryRewriter,
        *,
        memberships: MembershipStore,
        principal: Principal,
        policy_for_workspace: PolicyFactory,
        retrieve_for_workspace: RetrieveFactory,
        hybrid_alpha: float,
        hybrid_enabled: bool,
        max_input_length: int,
        max_workers: int = 4,
        membership_independent: bool = False,
        active_workspace_ids: Callable[[], Sequence[str]] | None = None,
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
        if max_workers < 1:
            raise ApplicationValidationError(
                f"max_workers must be >= 1, got {max_workers}"
            )
        self._query_rewriter = query_rewriter
        self._memberships = memberships
        self._principal = principal
        self._policy_for_workspace = policy_for_workspace
        self._retrieve_for_workspace = retrieve_for_workspace
        self._hybrid_alpha = float(hybrid_alpha)
        self._hybrid_enabled = bool(hybrid_enabled)
        self._max_input_length = max_input_length
        self._max_workers = max_workers
        self._membership_independent = membership_independent
        self._active_workspace_ids = active_workspace_ids

    def execute(self, request: RetrieveRequest) -> RewriteRetrieveResponse:
        """Rewrite once, fan out, pool, fuse once, return ranked hits."""
        try:
            return self._execute(request)
        except ApplicationValidationError:
            raise
        except CrossWorkspaceRetrievalError:
            raise
        except QueryRewriteFailure:
            raise
        except Exception as error:
            log_operation(
                logger,
                operation="cross_workspace_rewrite_retrieve",
                outcome="error",
                level=logging.ERROR,
                error_type=type(error).__name__,
            )
            raise

    def _execute(self, request: RetrieveRequest) -> RewriteRetrieveResponse:
        if len(request.query) > self._max_input_length:
            raise InputRejectedError(
                f"query must be at most {self._max_input_length} characters, "
                f"got {len(request.query)}"
            )
        reject_unsafe_query(request.query)
        # Identifier-only MCP lookups may send a blank query; skip rewrite so
        # we do not invent a retrieval string (#497).
        rewritten = (
            request.query if not request.query.strip() else self._rewrite(request.query)
        )

        eligible = list_eligible_workspaces(
            memberships=self._memberships,
            principal=self._principal,
            policy_for_workspace=self._policy_for_workspace,
            membership_independent=self._membership_independent,
            active_workspace_ids=(
                self._active_workspace_ids()
                if self._membership_independent and self._active_workspace_ids is not None
                else None
            ),
        )
        if not eligible:
            log_operation(
                logger,
                operation="cross_workspace_rewrite_retrieve",
                outcome="success",
                hit_count=0,
                eligible_count=0,
            )
            return RewriteRetrieveResponse(
                hits=(),
                original_query=request.query,
                rewritten_query=rewritten,
            )

        retrieve_request = RetrieveRequest(
            query=rewritten,
            retrieval_limit=request.retrieval_limit,
            metadata_filters=request.metadata_filters,
            project_id=request.project_id,
            contexts=request.contexts,
            identifiers=request.identifiers,
        )
        retrieve_cache: dict[str, RetrieveKnowledge] = {}
        retrieve_lock = Lock()
        channel_results = self._fan_out(
            eligible,
            retrieve_request,
            retrieve_cache=retrieve_cache,
            retrieve_lock=retrieve_lock,
        )

        exact_pool: list[ScoredChunk] = []
        vector_pool: list[ScoredChunk] = []
        lexical_pool: list[ScoredChunk] = []
        for workspace, exact, vector, lexical in channel_results:
            del workspace
            exact_pool.extend(exact)
            vector_pool.extend(vector)
            lexical_pool.extend(lexical)

        try:
            pinned_exact, pinning_applied, pinned_pairs = self._pin_pooled_exact(
                tuple(exact_pool),
                retrieve_request,
                retrieve_cache=retrieve_cache,
                retrieve_lock=retrieve_lock,
            )
            # Check every pinned copy before collapsing so an out-of-sync duplicate
            # of a unique source still fails closed.
            self._assert_pinned_exact_consistent(pinned_exact, retrieve_cache)
        except VectorStoreOutOfSync:
            raise
        except CrossWorkspaceRetrievalError:
            raise
        except Exception as error:
            raise CrossWorkspaceRetrievalError(
                "Cross-workspace retrieval failed for an eligible workspace",
                cause=error,
            ) from error
        exact_pool = (
            list(collapse_lookup_only_exact_copies(pinned_pairs, retrieve_request))
            if pinning_applied
            else list(pinned_exact)
        )
        hybrid = self._fuse_semantic(vector_pool, lexical_pool, request.retrieval_limit)
        merged = _merge_exact_hybrid(exact_pool, hybrid, request.retrieval_limit)
        hits = _tie_break_sort(merged)[: request.retrieval_limit]

        log_operation(
            logger,
            operation="cross_workspace_rewrite_retrieve",
            outcome="success",
            hit_count=len(hits),
            eligible_count=len(eligible),
        )
        return RewriteRetrieveResponse(
            hits=hits,
            original_query=request.query,
            rewritten_query=rewritten,
        )

    def _rewrite(self, query: str) -> str:
        try:
            rewritten = self._query_rewriter.rewrite(query)
        except QueryRewriterError as error:
            raise QueryRewriteFailure(str(error), cause=error) from error

        if not isinstance(rewritten, str) or not rewritten.strip():
            raise QueryRewriteFailure("Query rewrite returned a blank retrieval query")

        rewritten = rewritten.strip()
        if len(rewritten) > self._max_input_length:
            raise QueryRewriteFailure(
                "Rewritten query exceeded the maximum input length"
            )
        return rewritten

    def _cached_retrieve(
        self,
        workspace_id: str,
        retrieve_cache: dict[str, RetrieveKnowledge],
        retrieve_lock: Lock,
    ) -> RetrieveKnowledge:
        """Return the request-scoped retrieve stack for *workspace_id*.

        Args:
            workspace_id (str): Eligible workspace identifier.
            retrieve_cache (dict[str, RetrieveKnowledge]): Stacks built this
                request.
            retrieve_lock (Lock): Guards concurrent first-build in the fan-out.

        Returns:
            RetrieveKnowledge: Retrieve instance reused for this workspace.
        """
        with retrieve_lock:
            cached = retrieve_cache.get(workspace_id)
            if cached is not None:
                return cached
        retrieve = self._retrieve_for_workspace(workspace_id)
        with retrieve_lock:
            existing = retrieve_cache.get(workspace_id)
            if existing is not None:
                return existing
            retrieve_cache[workspace_id] = retrieve
            return retrieve

    def _fan_out(
        self,
        eligible: Sequence[EligibleWorkspace],
        request: RetrieveRequest,
        *,
        retrieve_cache: dict[str, RetrieveKnowledge],
        retrieve_lock: Lock,
    ) -> list[
        tuple[
            EligibleWorkspace,
            tuple[ScoredChunk, ...],
            tuple[ScoredChunk, ...],
            tuple[ScoredChunk, ...],
        ]
    ]:
        """Bounded parallel raw retrieve; preserve eligible order in results."""
        workers = min(self._max_workers, len(eligible))
        indexed: dict[
            int,
            tuple[
                EligibleWorkspace,
                tuple[ScoredChunk, ...],
                tuple[ScoredChunk, ...],
                tuple[ScoredChunk, ...],
            ],
        ] = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(
                    self._retrieve_one,
                    workspace,
                    request,
                    retrieve_cache,
                    retrieve_lock,
                ): index
                for index, workspace in enumerate(eligible)
            }
            for future in as_completed(futures):
                index = futures[future]
                workspace = eligible[index]
                try:
                    exact, vector, lexical = future.result()
                except (CrossWorkspaceRetrievalError, VectorStoreOutOfSync):
                    raise
                except Exception as error:
                    raise CrossWorkspaceRetrievalError(
                        "Cross-workspace retrieval failed for an eligible workspace",
                        cause=error,
                    ) from error
                indexed[index] = (workspace, exact, vector, lexical)
        return [indexed[i] for i in range(len(eligible))]

    def _retrieve_one(
        self,
        workspace: EligibleWorkspace,
        request: RetrieveRequest,
        retrieve_cache: dict[str, RetrieveKnowledge],
        retrieve_lock: Lock,
    ) -> tuple[
        tuple[ScoredChunk, ...],
        tuple[ScoredChunk, ...],
        tuple[ScoredChunk, ...],
    ]:
        try:
            retrieve = self._cached_retrieve(
                workspace.workspace_id, retrieve_cache, retrieve_lock
            )
            raw = retrieve.raw_retrieve_candidates(
                request, workspace_id=workspace.workspace_id
            )
        except VectorStoreOutOfSync:
            raise
        except Exception as error:
            raise CrossWorkspaceRetrievalError(
                "Cross-workspace retrieval failed for an eligible workspace",
                cause=error,
            ) from error

        project_ids_for = retrieve.project_ids_for
        if project_ids_for is None:
            # Fail-closed: no project resolver → drop all channels.
            return ((), (), ())

        exact = filter_hits_by_readable_projects(
            raw.exact,
            readable_projects=workspace.readable_projects,
            project_ids_for=project_ids_for,
        )
        vector = filter_hits_by_readable_projects(
            raw.vector,
            readable_projects=workspace.readable_projects,
            project_ids_for=project_ids_for,
        )
        lexical = filter_hits_by_readable_projects(
            raw.lexical,
            readable_projects=workspace.readable_projects,
            project_ids_for=project_ids_for,
        )
        # Hit-scoped consistency after ACL so unreadable projects never trip
        # VectorStoreOutOfSync for Chat/MCP (#574). Unpinned exact aliases are
        # checked after pooled uniqueness decides which exact hits are kept.
        retrieve.assert_hit_sources_consistent((*vector, *lexical))
        ws = workspace.workspace_id
        return (
            tuple(stamp_workspace_id(hit, ws) for hit in exact),
            tuple(stamp_workspace_id(hit, ws) for hit in vector),
            tuple(stamp_workspace_id(hit, ws) for hit in lexical),
        )

    def _pin_pooled_exact(
        self,
        exact: Sequence[ScoredChunk],
        request: RetrieveRequest,
        *,
        retrieve_cache: dict[str, RetrieveKnowledge],
        retrieve_lock: Lock,
    ) -> tuple[
        tuple[ScoredChunk, ...],
        bool,
        tuple[tuple[ScoredChunk, ArtifactDescriptor], ...],
    ]:
        """Pin authorized exact hits after pooling, using pooled uniqueness.

        Fake retrieves without ``descriptor_for`` keep canned exact hits so
        existing orchestrator tests remain valid. Production composition wires
        ``descriptor_for``. Retrieve stacks are reused from this request's
        cache so composition factories run once per eligible workspace.
        Copies of one identity stay uncollapsed here so consistency can still
        inspect every pinned workspace copy.

        Args:
            exact (Sequence[ScoredChunk]): ACL-filtered exact hits pooled
                across eligible workspaces.
            request (RetrieveRequest): Rewritten retrieval request.
            retrieve_cache (dict[str, RetrieveKnowledge]): Stacks built this
                request.
            retrieve_lock (Lock): Guards retrieve cache access.

        Returns:
            tuple: Pinned hits, whether descriptor-backed pinning ran, and
                the pinned hit/descriptor pairs. ``False`` means canned
                exact hits were returned unchanged.
        """
        if not exact:
            return ((), False, ())
        resolved: list[tuple[ScoredChunk, ArtifactDescriptor]] = []
        for hit in exact:
            workspace_id = workspace_id_from_hit(hit)
            if not workspace_id:
                return (tuple(exact), False, ())
            retrieve = self._cached_retrieve(
                workspace_id, retrieve_cache, retrieve_lock
            )
            descriptor_for = getattr(retrieve, "descriptor_for", None)
            if not callable(descriptor_for):
                return (tuple(exact), False, ())
            descriptor = descriptor_for(hit.chunk.reference)
            if descriptor is None:
                continue
            resolved.append((hit, descriptor))
        pinned_hits = pin_authorized_exact_hits(tuple(resolved), request)
        pinned_ids = {id(hit) for hit in pinned_hits}
        pinned_pairs = tuple(
            pair for pair in resolved if id(pair[0]) in pinned_ids
        )
        return (pinned_hits, True, pinned_pairs)

    def _assert_pinned_exact_consistent(
        self,
        hits: Sequence[ScoredChunk],
        retrieve_cache: dict[str, RetrieveKnowledge],
    ) -> None:
        """Fail closed for pinned exact sources after pooled uniqueness.

        Args:
            hits (Sequence[ScoredChunk]): Exact hits that survived pooled pin.
            retrieve_cache (dict[str, RetrieveKnowledge]): Stacks built this
                request, keyed by workspace id.
        """
        grouped: dict[str, list[ScoredChunk]] = {}
        for hit in hits:
            workspace_id = workspace_id_from_hit(hit)
            if not workspace_id:
                continue
            grouped.setdefault(workspace_id, []).append(hit)
        for workspace_id, workspace_hits in grouped.items():
            retrieve = retrieve_cache.get(workspace_id)
            if retrieve is None:
                continue
            retrieve.assert_hit_sources_consistent(workspace_hits)

    def _fuse_semantic(
        self,
        vector: Sequence[ScoredChunk],
        lexical: Sequence[ScoredChunk],
        limit: int,
    ) -> tuple[ScoredChunk, ...]:
        if not self._hybrid_enabled:
            return _tie_break_sort(vector)[:limit]
        if self._hybrid_alpha == 0.0:
            return _normalized_hits(vector)[:limit]
        if self._hybrid_alpha == 1.0:
            return _normalized_hits(lexical)[:limit]
        return _fuse_pooled(
            vector,
            lexical,
            hybrid_alpha=self._hybrid_alpha,
            limit=limit,
        )
