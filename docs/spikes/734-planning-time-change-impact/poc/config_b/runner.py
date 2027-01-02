"""Config B runner — Kernector RAG plus Graphify code evidence."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Sequence

from application.project.assemble_context import AssembleProjectContextRequest
from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    diagnose_prediction_citations,
    summarize_citation_validity,
    validate_prediction_citations,
)
from contracts.evaluation_modes import EvaluationMode, tag_result
from contracts.predictions import validate_prediction

from poc.citation_catalog import case_citation_catalog
from poc.eval_context import EvalRunContext
from poc.graphify_cli import (
    GraphifyCliError,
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
from poc.relationship_filters import validate_relationship_filters
from poc.runner import _as_sequence, _summarize


class ConfigBRunnerError(ValueError):
    """Raised when Config B cannot combine RAG and Graphify evidence."""


@dataclass(frozen=True)
class ConfigBRunResult:
    """Graphify-assisted RAG prediction and retrieval provenance."""

    prediction: dict[str, Any]
    graphify: GraphifyRetrieval
    citations_valid: bool | None
    citation_error: str | None
    query_truncated: bool
    ask_run: dict[str, Any] | None
    mode: str
    acceptance_grade: bool
    claim_citation_valid: int = 0
    claim_citation_total: int = 0


def run_config_b_case(
    ctx: EvalRunContext,
    *,
    planning_snapshot: dict[str, Any],
    assemble_fn: Callable[[AssembleProjectContextRequest], Any],
    list_relationships_fn: Callable[..., Any],
    ask: Any,
    ask_request_factory: Any,
    citation_context: CitationContext,
    graph_paths: Sequence[Any],
    graphify_bin: Any,
    graphify_query: str,
    relationship_filters: dict[str, str] | None = None,
    adapter_version: str = "0.1.0-b",
    shopnova_content: bool = True,
    max_input_length: int = 10_000,
    graphify_max_chars: int = 3500,
    evaluation_mode: str = "exploratory",
    retrieve_fn: Callable[..., GraphifyRetrieval] | None = None,
    oasdiff_summary: str | None = None,
) -> ConfigBRunResult:
    """
    Execute Config B: RAG assemble/relationships plus real Graphify retrieval.

    Graphify evidence is fused into the same downstream impact reasoner used by
    Config A. Graphify runtime failures fail closed and do not drop to RAG-only.

    Args:
        ctx (EvalRunContext): Trusted evaluation context with Config B pins.
        planning_snapshot (dict[str, Any]): Planning snapshot.
        assemble_fn (Callable): Product assemble use case.
        list_relationships_fn (Callable): Product relationship list use case.
        ask (Any): AskKnowledge use case.
        ask_request_factory (Any): Ask request factory.
        citation_context (CitationContext): Citation validation context.
        graph_paths (Sequence): Graphify ``graph.json`` paths.
        graphify_bin (Any): Graphify executable path.
        graphify_query (str): Query sent to Graphify.
        relationship_filters (dict[str, str] | None): Optional filters.
        adapter_version (str): Adapter version.
        shopnova_content (bool): Whether the case uses ShopNova content.
        max_input_length (int): Ask input cap.
        graphify_max_chars (int): Bounded Graphify evidence character budget.
        evaluation_mode (str): ``exploratory`` or ``acceptance``.
        retrieve_fn (Callable | None): Optional retrieval seam for tests.
        oasdiff_summary (str | None): Optional persisted oasdiff findings for
            combined Config H1 prompts.

    Returns:
        ConfigBRunResult: Fused prediction and Graphify provenance.

    Raises:
        ConfigBRunnerError: Authorization, Graphify, pin, or citation-path failure.
    """
    if ctx.pins.get("config") != "B":
        raise ConfigBRunnerError("Config B runner requires pins.config == 'B'")
    if shopnova_content and not ctx.shopnova_eval_authorized:
        raise ConfigBRunnerError("ShopNova evaluation is not authorized for Config B")
    pinned_prompt_hash = ctx.pins.get("prompt_content_hashes", {}).get(IMPACT_PROMPT_KEY)
    if pinned_prompt_hash != impact_prompt_content_hash():
        raise ConfigBRunnerError("Config B prompt hash pin mismatch")
    enforce_planning_snapshot(
        planning_snapshot,
        evidence_cutoff_at=ctx.evidence_cutoff_at,
        evaluation_mode=evaluation_mode,
        error_cls=ConfigBRunnerError,
    )

    retrieve = retrieve_fn or retrieve_graphify_evidence
    try:
        graphify = retrieve(
            query=graphify_query,
            graph_paths=graph_paths,
            graphify_bin=graphify_bin,
        )
    except GraphifyCliError as exc:
        raise ConfigBRunnerError(str(exc)) from exc

    revision_at = graphify_revision_at(
        graphify,
        planning_snapshot,
        evidence_cutoff_at=ctx.evidence_cutoff_at,
        error_cls=ConfigBRunnerError,
    )
    citation_context = merge_graphify_citation_evidence(
        citation_context,
        graphify,
        revision_at=revision_at,
    )

    filters = validate_relationship_filters(relationship_filters)
    assemble_bundle = assemble_fn(
        AssembleProjectContextRequest(
            project_id=ctx.project_id,
            caller=ctx.caller,
            query=ctx.query,
            token_budget=int(ctx.pins.get("assemble_token_budget") or 4000),
            anchors=(ctx.source_id,) if ctx.source_id else (),
        )
    )
    relationships = list_relationships_fn(ctx.project_id, ctx.source_id, filters=filters)
    assemble_summary = _summarize(assemble_bundle)
    relationship_summary = _summarize(_as_sequence(relationships))
    relationship_items = _as_sequence(relationships)
    # Dedicated Graphify lane. Compute share caps first, then select Graphify
    # hits to fit the Graphify lane — not the default graphify_max_chars alone.
    # query_truncated then means Graphify overflow / hard cap, not expected
    # shrinking of long RAG assemble text into its budget lane.
    a_share, r_share, g_share = 0.45, 0.25, 0.30
    suffix_labels = len("Assemble context: \nRelationships: \nGraphify evidence: \n")
    trailer_template = (
        "\nGraphify selected={sel} dropped={drop} commands={cmds}"
    )
    trailer_reserve = len(
        trailer_template.format(sel=9999, drop=9999, cmds=9999)
    )

    def _lane_caps(catalog: str) -> tuple[int, int, int]:
        """Return assemble, relationship, and Graphify caps for one catalog."""
        catalog_block = ""
        if catalog:
            catalog_block = (
                "Citation support catalog:\n"
                f"{catalog}\n"
                "Cite an evidence_ref only if its supports list includes the "
                "claimed target_id and its kinds list includes the claimed kind. "
                "Citing only the claimed target_id is insufficient, even if that "
                "artifact lists itself in supports. evidence_refs must include a "
                "different artifact whose supports list includes the claimed "
                "target_id. If no such independent artifact is visible, abstain. "
                "Entries with kinds=(none) cannot support Jira, requirement, or "
                "test claims.\n"
            )
        header = (
            "Identify planning-time change impacts with evidence citations.\n"
            "Cite only identifiers present in the supplied evidence. "
            "If evidence is insufficient for a dimension, abstain.\n"
            "Do not list a dimension in abstained_dimensions or "
            "unsupported_dimensions when any impact already maps to that "
            "dimension. Use dimension names, not impact kinds.\n"
            "Match kind to cited source type. Graphify labels and file paths "
            "are not Jira, requirement, or test target_ids. Cite an independent "
            "supporting artifact, not only the source ticket.\n"
            f"{catalog_block}"
            "Return JSON with keys: impacts, abstained_dimensions, "
            "unsupported_dimensions, no_impact, product_gaps.\n"
            f"Planning snapshot: {json.dumps(planning_snapshot, sort_keys=True)}\n"
        )
        lane_budget = max(0, max_input_length - len(header) - suffix_labels)
        share_total = a_share + r_share + g_share
        assemble_cap = max(0, int(lane_budget * (a_share / share_total)))
        rels_cap = max(0, int(lane_budget * (r_share / share_total)))
        graphify_cap = max(0, lane_budget - assemble_cap - rels_cap)
        return assemble_cap, rels_cap, graphify_cap

    def _catalog_for(extra_ids: tuple[str, ...]) -> str:
        """Build the visible-evidence catalog for the current Graphify selection."""
        return case_citation_catalog(
            citation_context,
            assemble_bundle=assemble_bundle,
            relationship_items=relationship_items,
            assemble_summary=assemble_summary,
            relationship_summary=relationship_summary,
            source_id=ctx.source_id,
            extra_ids=extra_ids,
        )

    # First pass uses the RAG catalog. Rebuild after selection, then reselect
    # so Graphify IDs counted in the catalog remain visible in the query.
    # Catalog growth after a selection can shrink the Graphify cap. Never grow
    # the select budget after that shrink: otherwise catalog/select oscillates
    # until the iteration cap, then fail-closed slicing marks truncation.
    extra_ids: tuple[str, ...] = ()
    select_budget = min(
        graphify_max_chars,
        max(0, _lane_caps(_catalog_for(()))[2] - trailer_reserve),
    )
    selection = select_graphify_evidence(graphify, max_chars=select_budget)
    citation_catalog = _catalog_for(())
    assemble_cap, rels_cap, graphify_cap = _lane_caps(citation_catalog)
    graphify_block = ""
    for _ in range(64):
        extra_ids = tuple(hit.evidence_id for hit in selection.hits)
        citation_catalog = _catalog_for(extra_ids)
        assemble_cap, rels_cap, graphify_cap = _lane_caps(citation_catalog)
        select_budget = min(
            select_budget,
            graphify_max_chars,
            max(0, graphify_cap - trailer_reserve),
        )
        reselection = select_graphify_evidence(graphify, max_chars=select_budget)
        graphify_block = (
            f"{format_graphify_evidence(reselection)}"
            f"{trailer_template.format(sel=len(reselection.hits), drop=len(reselection.dropped), cmds=len(graphify.commands))}"
        )
        selection = reselection
        new_ids = tuple(hit.evidence_id for hit in selection.hits)
        # Accept only after the catalog of the NEW selection still fits.
        citation_catalog = _catalog_for(new_ids)
        assemble_cap, rels_cap, graphify_cap = _lane_caps(citation_catalog)
        if new_ids == extra_ids and len(graphify_block) <= graphify_cap:
            extra_ids = new_ids
            break
        if len(graphify_block) > graphify_cap:
            select_budget = min(
                select_budget,
                max(0, graphify_cap - trailer_reserve),
            )
    else:
        citation_catalog = _catalog_for(tuple(hit.evidence_id for hit in selection.hits))
        assemble_cap, rels_cap, graphify_cap = _lane_caps(citation_catalog)
        graphify_block = (
            f"{format_graphify_evidence(selection)}"
            f"{trailer_template.format(sel=len(selection.hits), drop=len(selection.dropped), cmds=len(graphify.commands))}"
        )
    bound_gaps: list[str] = []
    if len(assemble_summary) > assemble_cap:
        bound_gaps.append("assemble_bounded_to_budget_share")
    if len(relationship_summary) > rels_cap:
        bound_gaps.append("relationship_bounded_to_budget_share")
    graphify_lane_overflow = len(graphify_block) > graphify_cap
    if graphify_lane_overflow:
        bound_gaps.append("graphify_lane_truncated")
        graphify_block = graphify_block[:graphify_cap]
    query, hard_truncated = build_impact_query(
        planning_snapshot=planning_snapshot,
        assemble_summary=assemble_summary[:assemble_cap],
        relationship_summary=relationship_summary[:rels_cap],
        graphify_summary=graphify_block,
        max_input_length=max_input_length,
        assemble_budget_share=a_share,
        relationship_budget_share=r_share,
        graphify_budget_share=g_share,
        citation_catalog=citation_catalog,
        oasdiff_summary=oasdiff_summary,
    )
    # Intentional assemble/rels bounding is not the Graphify truncation defect.
    # Ranked selection that drops hits under budget is recorded as
    # graphify_evidence_bounded / dropped counts — not query_truncated.
    truncated = graphify_lane_overflow or hard_truncated
    raw, ask_run = run_impact_reasoning(
        ask,
        ask_request_factory=ask_request_factory,
        query=query,
        case_id=ctx.case_id,
        adapter_version=adapter_version,
        pins=dict(ctx.pins),
        retrieval_limit=ctx.pins.get("retrieval_limit"),
        settings=dict(ctx.pins.get("decoding") or {}),
        max_input_length=max_input_length,
    )
    gaps = list(raw.get("product_gaps") or [])
    gaps.extend(bound_gaps)
    gaps.append(f"graphify_hit_count={len(graphify.hits)}")
    gaps.append(f"graphify_selected_count={len(selection.hits)}")
    gaps.append(f"graphify_dropped_count={len(selection.dropped)}")
    if selection.dropped:
        gaps.append("graphify_evidence_bounded")
    if truncated:
        gaps.append("query_truncated_to_max_input_length")
    raw = {**raw, "config": "B", "pins": dict(ctx.pins), "product_gaps": gaps}
    prediction = validate_prediction(raw)
    citations_valid, citation_error, claim_valid, claim_total = _citation_status(
        raw, prediction, citation_context
    )
    tagged = tag_result(mode=EvaluationMode(evaluation_mode), measured=True, metrics={})
    return ConfigBRunResult(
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
        claim_citation_valid=claim_valid,
        claim_citation_total=claim_total,
    )


def _citation_status(
    raw: dict[str, Any],
    prediction: Any,
    citation_context: CitationContext,
) -> tuple[bool | None, str | None, int, int]:
    if raw.get("citations_valid") is False:
        diagnoses = diagnose_prediction_citations(
            prediction.impacts, context=citation_context
        )
        summary = summarize_citation_validity(diagnoses)
        return False, "citations_valid forced false by impact parser", summary.claim_valid_count, summary.claim_total
    if not prediction.impacts:
        return None, None, 0, 0
    diagnoses = diagnose_prediction_citations(prediction.impacts, context=citation_context)
    summary = summarize_citation_validity(diagnoses)
    try:
        validate_prediction_citations(prediction.impacts, context=citation_context)
        return True, None, summary.claim_valid_count, summary.claim_total
    except CitationValidationError as exc:
        return False, str(exc), summary.claim_valid_count, summary.claim_total
