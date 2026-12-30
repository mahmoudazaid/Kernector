"""Config C runner — Graphify-primary retrieval with no RAG fallback."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

from contracts.cases import CORE_DIMENSIONS
from contracts.citation_validation import CitationContext
from contracts.evaluation_modes import EvaluationMode, tag_result
from contracts.predictions import validate_prediction

from poc.citation_catalog import case_citation_catalog
from poc.config_b.runner import _citation_status
from poc.config_c.graphify_retriever import GraphifyEvidenceRetriever, RetrievalProbe
from poc.eval_context import EvalRunContext
from poc.graphify_cli import (
    GraphifyCliError,
    GraphifyEvidenceSelection,
    GraphifyRetrieval,
    format_graphify_evidence,
    merge_graphify_citation_evidence,
    retrieve_graphify_evidence,
    select_graphify_evidence,
)
from poc.eval_snapshot_gate import (
    acceptance_grade_for_snapshot,
    enforce_planning_snapshot,
    graphify_revision_at,
)
from poc.impact_reasoner import build_impact_query, run_impact_reasoning
from poc.prompts import IMPACT_PROMPT_KEY, impact_prompt_content_hash


class ConfigCRunnerError(ValueError):
    """Raised when Config C cannot retrieve Graphify evidence."""


@dataclass(frozen=True)
class ConfigCRunResult:
    """Graphify-primary prediction and retrieval provenance."""

    prediction: dict[str, Any]
    graphify: GraphifyRetrieval | None
    citations_valid: bool | None
    citation_error: str | None
    query_truncated: bool
    ask_run: dict[str, Any] | None
    mode: str
    acceptance_grade: bool
    rag_fallback_used: bool
    claim_citation_valid: int = 0
    claim_citation_total: int = 0
    retrieval_probe: RetrievalProbe | None = None
    selection: GraphifyEvidenceSelection | None = None


class _GraphifyIsolatedAsk:
    """Wrap AskKnowledge so rewrite/retrieve is GraphifyEvidenceRetriever only."""

    def __init__(self, inner: Any, retriever: GraphifyEvidenceRetriever) -> None:
        self._inner = inner
        self._retriever = retriever
        if not hasattr(inner, "_rewrite_and_retrieve"):
            raise ConfigCRunnerError(
                "Config C isolation requires AskKnowledge-like "
                "_rewrite_and_retrieve; provide ask_factory instead"
            )

    def execute(self, request: Any, settings: Any = None) -> Any:
        original = self._inner._rewrite_and_retrieve
        cross = getattr(self._inner, "_cross_workspace", None)
        keep = getattr(self._inner, "_keep_retrieved_hits", False)
        threshold = getattr(self._inner, "_relevance_threshold", 0.0)
        self._inner._rewrite_and_retrieve = self._retriever
        self._inner._cross_workspace = None
        self._inner._keep_retrieved_hits = True
        self._inner._relevance_threshold = 0.0
        try:
            return self._inner.execute(request, settings)
        finally:
            self._inner._rewrite_and_retrieve = original
            self._inner._cross_workspace = cross
            self._inner._keep_retrieved_hits = keep
            self._inner._relevance_threshold = threshold


def _default_ask_factory(
    selection: GraphifyEvidenceSelection,
    *,
    base_ask: Any,
    probe: RetrievalProbe,
) -> Any:
    retriever = GraphifyEvidenceRetriever(
        selection,
        probe=probe,
        max_chars=selection.max_chars,
        selected_hits=selection.hits,
    )
    return _GraphifyIsolatedAsk(base_ask, retriever)


def run_config_c_case(
    ctx: EvalRunContext,
    *,
    planning_snapshot: dict[str, Any],
    ask: Any,
    ask_request_factory: Any,
    citation_context: CitationContext,
    graph_paths: Sequence[Any],
    graphify_bin: Any,
    graphify_query: str,
    adapter_version: str = "0.1.0-c",
    shopnova_content: bool = True,
    max_input_length: int = 10_000,
    graphify_max_chars: int = 3500,
    evaluation_mode: str = "exploratory",
    retrieve_fn: Callable[..., GraphifyRetrieval] | None = None,
    ask_factory: Callable[[GraphifyEvidenceSelection], Any] | None = None,
    oasdiff_summary: str | None = None,
) -> ConfigCRunResult:
    """
    Execute Config C using Graphify as the sole retrieval source.

    Baseline RAG / vector / BM25 / AskKnowledge rewrite-retrieve are not used.
    Empty Graphify hits abstain. Shared LLM reasoning consumes only Graphify
    evidence injected via ``GraphifyEvidenceRetriever``.

    Args:
        ctx (EvalRunContext): Trusted evaluation context with Config C pins.
        planning_snapshot (dict[str, Any]): Planning snapshot.
        ask (Any): AskKnowledge use case (rewired for Graphify-only retrieve).
        ask_request_factory (Any): Ask request factory.
        citation_context (CitationContext): Citation validation context.
        graph_paths (Sequence): Graphify ``graph.json`` paths.
        graphify_bin (Any): Graphify executable path.
        graphify_query (str): Query sent to Graphify.
        adapter_version (str): Adapter version.
        shopnova_content (bool): Whether the case uses ShopNova content.
        max_input_length (int): Ask input cap.
        graphify_max_chars (int): Bounded Graphify evidence budget.
        evaluation_mode (str): ``exploratory`` or ``acceptance``.
        retrieve_fn (Callable | None): Optional retrieval seam for tests.
        ask_factory (Callable | None): Optional factory building Graphify-only ask.
        oasdiff_summary (str | None): Optional persisted oasdiff findings for
            combined Config H2 prompts.

    Returns:
        ConfigCRunResult: Graphify-primary prediction.

    Raises:
        ConfigCRunnerError: Authorization, Graphify, or pin failure.
    """
    if ctx.pins.get("config") != "C":
        raise ConfigCRunnerError("Config C runner requires pins.config == 'C'")
    if shopnova_content and not ctx.shopnova_eval_authorized:
        raise ConfigCRunnerError("ShopNova evaluation is not authorized for Config C")
    pinned_prompt_hash = ctx.pins.get("prompt_content_hashes", {}).get(IMPACT_PROMPT_KEY)
    if pinned_prompt_hash != impact_prompt_content_hash():
        raise ConfigCRunnerError("Config C prompt hash pin mismatch")
    enforce_planning_snapshot(
        planning_snapshot,
        evidence_cutoff_at=ctx.evidence_cutoff_at,
        evaluation_mode=evaluation_mode,
        error_cls=ConfigCRunnerError,
    )

    retrieve = retrieve_fn or retrieve_graphify_evidence
    try:
        graphify = retrieve(
            query=graphify_query,
            graph_paths=graph_paths,
            graphify_bin=graphify_bin,
        )
    except GraphifyCliError as exc:
        raise ConfigCRunnerError(str(exc)) from exc

    revision_at = graphify_revision_at(
        graphify,
        planning_snapshot,
        evidence_cutoff_at=ctx.evidence_cutoff_at,
        error_cls=ConfigCRunnerError,
    )
    citation_context = merge_graphify_citation_evidence(
        citation_context,
        graphify,
        revision_at=revision_at,
    )

    if not graphify.hits:
        raw = {
            "case_id": ctx.case_id,
            "config": "C",
            "adapter_version": adapter_version,
            "pins": dict(ctx.pins),
            "impacts": [],
            "abstained_dimensions": sorted(CORE_DIMENSIONS),
            "unsupported_dimensions": [],
            "no_impact": False,
            "product_gaps": [
                "graphify_no_hits",
                "no_rag_fallback",
                "graphify_only_retrieval",
            ],
            "citations_valid": None,
        }
        validate_prediction(raw)
        tagged = tag_result(mode=EvaluationMode(evaluation_mode), measured=True, metrics={})
        return ConfigCRunResult(
            prediction=raw,
            graphify=graphify,
            citations_valid=None,
            citation_error=None,
            query_truncated=False,
            ask_run=None,
            mode=tagged["mode"],
            acceptance_grade=acceptance_grade_for_snapshot(
                tagged_acceptance_grade=bool(tagged["acceptance_grade"]),
                planning_snapshot=planning_snapshot,
            ),
            rag_fallback_used=False,
        )

    selection = select_graphify_evidence(
        graphify, max_chars=graphify_max_chars
    )
    if not selection.hits:
        raw = {
            "case_id": ctx.case_id,
            "config": "C",
            "adapter_version": adapter_version,
            "pins": dict(ctx.pins),
            "impacts": [],
            "abstained_dimensions": sorted(CORE_DIMENSIONS),
            "unsupported_dimensions": [],
            "no_impact": False,
            "product_gaps": [
                "graphify_insufficient_after_selection",
                "no_rag_fallback",
                "graphify_only_retrieval",
            ],
            "citations_valid": None,
        }
        validate_prediction(raw)
        tagged = tag_result(mode=EvaluationMode(evaluation_mode), measured=True, metrics={})
        return ConfigCRunResult(
            prediction=raw,
            graphify=graphify,
            citations_valid=None,
            citation_error=None,
            query_truncated=False,
            ask_run=None,
            mode=tagged["mode"],
            acceptance_grade=acceptance_grade_for_snapshot(
                tagged_acceptance_grade=bool(tagged["acceptance_grade"]),
                planning_snapshot=planning_snapshot,
            ),
            rag_fallback_used=False,
            selection=selection,
        )

    probe = RetrievalProbe()
    if ask_factory is not None:
        isolated_ask = ask_factory(selection)
    else:
        isolated_ask = _default_ask_factory(selection, base_ask=ask, probe=probe)

    # Planning snapshot in the user query; Graphify evidence arrives via retrieval.
    graphify_ids = tuple(hit.evidence_id for hit in selection.hits)
    graphify_preview = format_graphify_evidence(selection)[:1200]
    citation_catalog = case_citation_catalog(
        citation_context,
        assemble_summary="",
        relationship_summary=graphify_preview,
        extra_ids=graphify_ids,
    )
    query, truncated = build_impact_query(
        planning_snapshot=planning_snapshot,
        assemble_summary=(
            "Graphify-primary retrieval; Kernector RAG assemble was not invoked. "
            "Code evidence is supplied only through Graphify retrieval hits. "
            "If no catalog entry can support a Jira, requirement, or test "
            "claim, abstain on that dimension."
        ),
        relationship_summary=(
            f"Selected Graphify hits={len(selection.hits)}; "
            f"dropped={len(selection.dropped)}; "
            f"preview:\n{graphify_preview}"
        ),
        max_input_length=max_input_length,
        assemble_budget_share=0.25,
        relationship_budget_share=0.55,
        citation_catalog=citation_catalog,
        oasdiff_summary=oasdiff_summary,
    )
    raw, ask_run = run_impact_reasoning(
        isolated_ask,
        ask_request_factory=ask_request_factory,
        query=query,
        case_id=ctx.case_id,
        adapter_version=adapter_version,
        pins=dict(ctx.pins),
        retrieval_limit=max(len(selection.hits), int(ctx.pins.get("retrieval_limit") or 8)),
        settings=dict(ctx.pins.get("decoding") or {}),
        max_input_length=max_input_length,
    )
    gaps = list(raw.get("product_gaps") or [])
    gaps.extend(
        [
            f"graphify_hit_count={len(graphify.hits)}",
            f"graphify_selected_count={len(selection.hits)}",
            f"graphify_dropped_count={len(selection.dropped)}",
            "graphify_only_retrieval",
            "no_assemble_rag",
        ]
    )
    # Isolation is structural: Config C replaces AskKnowledge retrieval with
    # GraphifyEvidenceRetriever. Unmeasured probe counters are not treated as
    # evidence that vector/embed/rewrite paths stayed unused.
    if probe.retriever_class and probe.retriever_class != "GraphifyEvidenceRetriever":
        gaps.append("askknowledge_product_rag_still_invoked")
        gaps.append(f"retrieval_probe_class={probe.retriever_class}")
    if truncated:
        gaps.append("query_truncated_to_max_input_length")
    if selection.dropped:
        gaps.append("graphify_evidence_bounded")
    raw = {**raw, "config": "C", "pins": dict(ctx.pins), "product_gaps": gaps}
    prediction = validate_prediction(raw)
    citations_valid, citation_error, claim_valid, claim_total = _citation_status(
        raw, prediction, citation_context
    )
    tagged = tag_result(mode=EvaluationMode(evaluation_mode), measured=True, metrics={})
    return ConfigCRunResult(
        prediction={
            **raw,
            "citations_valid": citations_valid,
            "claim_citation_valid": claim_valid,
            "claim_citation_total": claim_total,
        },
        graphify=graphify,
        citations_valid=citations_valid,
        citation_error=citation_error,
        query_truncated=truncated,
        ask_run=ask_run,
        mode=tagged["mode"],
        acceptance_grade=acceptance_grade_for_snapshot(
            tagged_acceptance_grade=bool(tagged["acceptance_grade"]),
            planning_snapshot=planning_snapshot,
        ),
        rag_fallback_used=False,
        claim_citation_valid=claim_valid,
        claim_citation_total=claim_total,
        retrieval_probe=probe,
        selection=selection,
    )
