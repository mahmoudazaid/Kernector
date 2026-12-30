"""Config A case runner — assemble + relationships + ask + citation validation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from application.project.assemble_context import AssembleProjectContextRequest
from contracts.cases import FORBIDDEN_GT_KEYS
from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    diagnose_prediction_citations,
    summarize_citation_validity,
    validate_prediction_citations,
)
from contracts.eligibility import planning_snapshot_reconstructable
from contracts.snapshot_policy import SnapshotPolicyError, require_mode_snapshot
from contracts.freeze import validate_run_record_pins
from contracts.predictions import validate_prediction

from poc.citation_catalog import case_citation_catalog
from poc.eval_context import EvalRunContext
from poc.impact_reasoner import build_impact_query, run_impact_reasoning
from poc.prompts import IMPACT_PROMPT_KEY, impact_prompt_content_hash
from poc.relationship_filters import validate_relationship_filters


@dataclass(frozen=True)
class ConfigARunResult:
    """Validated prediction + citation / truncation provenance.

    ``citations_valid`` is ``None`` (NOT_APPLICABLE) when there are no impact
    claims requiring citations; ``True``/``False`` otherwise.
    """

    prediction: dict[str, Any]
    citations_valid: bool | None
    citation_error: str | None
    relationships_omitted: int = 0
    query_truncated: bool = False
    ask_run: dict[str, Any] | None = None
    claim_citation_valid: int = 0
    claim_citation_total: int = 0


class ConfigARunnerError(ValueError):
    """Raised for unauthorized ShopNova eval or non-reconstructable state."""


def run_config_a_case(
    ctx: EvalRunContext,
    *,
    planning_snapshot: dict[str, Any],
    assemble_fn: Callable[[AssembleProjectContextRequest], Any],
    list_relationships_fn: Callable[..., Any],
    ask: Any,
    ask_request_factory: Any,
    citation_context: CitationContext,
    relationship_filters: dict[str, str] | None = None,
    adapter_version: str = "0.1.0",
    shopnova_content: bool = True,
    max_input_length: int = 10_000,
    evaluation_mode: str = "exploratory",
    oasdiff_summary: str | None = None,
) -> ConfigARunResult:
    """
    Execute Config A pipeline for one case.

    Never reads ground truth. ShopNova content is the default path and requires
    evaluation authorization (pass ``shopnova_content=False`` for synthetic).
    Assemble/list call sites use product request shapes.

    Args:
        ctx (EvalRunContext): Trusted evaluation context.
        planning_snapshot (dict[str, Any]): Reconstructable planning snapshot.
        assemble_fn (Callable): Product assemble use case.
        list_relationships_fn (Callable): Product relationship list use case.
        ask (Any): AskKnowledge use case.
        ask_request_factory (Any): Factory for ask requests.
        citation_context (CitationContext): Citation validation context.
        relationship_filters (dict[str, str] | None): Optional relationship filters.
        adapter_version (str): Adapter version string.
        shopnova_content (bool): Whether the case uses ShopNova content.
        max_input_length (int): Ask input length cap.
        evaluation_mode (str): ``exploratory`` or ``acceptance``.

    Returns:
        ConfigARunResult: Validated prediction and run metadata.

    Raises:
        ConfigARunnerError: Authorization, pins, snapshot, or prediction failure.
    """
    if shopnova_content and not ctx.shopnova_eval_authorized:
        raise ConfigARunnerError(
            "ShopNova evaluation is not authorized for Config A content runs"
        )

    pins = validate_run_record_pins(ctx.pins)
    expected_prompt_hash = impact_prompt_content_hash()
    pinned_prompt_hash = pins.prompt_content_hashes.get(IMPACT_PROMPT_KEY)
    if pinned_prompt_hash != expected_prompt_hash:
        raise ConfigARunnerError(
            f"prompt_content_hashes[{IMPACT_PROMPT_KEY!r}] must equal "
            f"impact_prompt_content_hash(); got {pinned_prompt_hash!r}"
        )

    present_gt = FORBIDDEN_GT_KEYS.intersection(planning_snapshot)
    if present_gt:
        raise ConfigARunnerError(
            f"planning snapshot must not include GT fields: {sorted(present_gt)}"
        )
    if not planning_snapshot_reconstructable(planning_snapshot):
        raise ConfigARunnerError("planning snapshot not reconstructable")
    if evaluation_mode == "acceptance" or planning_snapshot.get("snapshot_origin"):
        try:
            require_mode_snapshot(
                planning_snapshot, evaluation_mode=evaluation_mode
            )
        except SnapshotPolicyError as exc:
            raise ConfigARunnerError(str(exc)) from exc
    snapshot_cutoff = str(planning_snapshot.get("evidence_cutoff_at") or "")
    if snapshot_cutoff != ctx.evidence_cutoff_at:
        raise ConfigARunnerError(
            "planning snapshot evidence_cutoff_at must equal ctx.evidence_cutoff_at"
        )

    _assert_citation_context_matches(ctx, citation_context)

    filters = validate_relationship_filters(relationship_filters)
    assemble_request = AssembleProjectContextRequest(
        project_id=ctx.project_id,
        caller=ctx.caller,
        query=ctx.query,
        token_budget=pins.assemble_token_budget,
        anchors=(ctx.source_id,) if ctx.source_id else (),
    )
    assemble_bundle = assemble_fn(assemble_request)
    relationships = list_relationships_fn(
        ctx.project_id,
        ctx.source_id,
        filters=filters,
    )

    relationship_items = _as_sequence(relationships)
    limit = pins.relationship_summary_limit
    omitted = 0
    if limit is not None and len(relationship_items) > limit:
        omitted = len(relationship_items) - limit
        relationship_items = relationship_items[:limit]

    assemble_summary = _summarize(assemble_bundle)
    relationship_summary = _summarize(relationship_items)
    citation_catalog = case_citation_catalog(
        citation_context,
        assemble_bundle=assemble_bundle,
        relationship_items=relationship_items,
        assemble_summary=assemble_summary,
        relationship_summary=relationship_summary,
        source_id=ctx.source_id,
    )
    # Dedicated assemble/relationship lanes so long assemble text cannot
    # wipe relationship identifiers. Intentional lane bounding is recorded
    # as product gaps; query_truncated remains the hard-cap overflow flag.
    a_share, r_share = 0.60, 0.40
    # Match build_impact_query: count the catalog once so relationship
    # evidence is not pre-sliced against a duplicated catalog header.
    catalog_block = ""
    if citation_catalog:
        catalog_block = (
            "Citation support catalog:\n"
            f"{citation_catalog}\n"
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
    suffix_labels = len("Assemble context: \nRelationships: \nGraphify evidence: \n")
    lane_budget = max(0, max_input_length - len(header) - suffix_labels)
    share_total = a_share + r_share
    # Keep the full relationship summary when it fits after the catalog.
    # A 40% share can drop relationship tails even though assemble can shrink.
    if len(relationship_summary) <= lane_budget:
        rels_cap = len(relationship_summary)
        assemble_cap = max(0, lane_budget - rels_cap)
    else:
        assemble_cap = max(0, int(lane_budget * (a_share / share_total)))
        rels_cap = max(0, lane_budget - assemble_cap)
    bound_gaps: list[str] = []
    if len(assemble_summary) > assemble_cap:
        bound_gaps.append("assemble_bounded_to_budget_share")
    if len(relationship_summary) > rels_cap:
        bound_gaps.append("relationship_bounded_to_budget_share")
    # Summaries are already fitted to the catalog-bearing header. Do not
    # re-apply share caps inside the query builder or relationship tails drop.
    query, lane_truncated = build_impact_query(
        planning_snapshot=planning_snapshot,
        assemble_summary=assemble_summary[:assemble_cap],
        relationship_summary=relationship_summary[:rels_cap],
        max_input_length=max_input_length,
        citation_catalog=citation_catalog,
        oasdiff_summary=oasdiff_summary,
    )
    # Intentional lane bounding is not overflow. Hard truncation is overflow
    # past the configured max_input_length.
    truncated = bool(lane_truncated and len(query) >= max_input_length)
    if lane_truncated and not truncated:
        if "assemble_bounded_to_budget_share" not in bound_gaps and len(
            assemble_summary
        ) > assemble_cap:
            bound_gaps.append("assemble_bounded_to_budget_share")
        if "relationship_bounded_to_budget_share" not in bound_gaps and len(
            relationship_summary
        ) > rels_cap:
            bound_gaps.append("relationship_bounded_to_budget_share")

    decoding = dict(pins.decoding)
    raw, ask_run = run_impact_reasoning(
        ask,
        ask_request_factory=ask_request_factory,
        query=query,
        case_id=ctx.case_id,
        adapter_version=adapter_version,
        pins=dict(ctx.pins),
        retrieval_limit=pins.retrieval_limit,
        settings=decoding,
        max_input_length=max_input_length,
    )
    _assert_ask_run_matches_pins(pins.model_id, ask_run)
    if truncated:
        gaps = list(raw.get("product_gaps") or [])
        if "query_truncated_to_max_input_length" not in gaps:
            gaps.append("query_truncated_to_max_input_length")
        raw = {**raw, "product_gaps": gaps}
    if omitted:
        gaps = list(raw.get("product_gaps") or [])
        gap = f"relationships_omitted:{omitted}"
        if gap not in gaps:
            gaps.append(gap)
        raw = {**raw, "product_gaps": gaps}
    if bound_gaps:
        gaps = list(raw.get("product_gaps") or [])
        for gap in bound_gaps:
            if gap not in gaps:
                gaps.append(gap)
        raw = {**raw, "product_gaps": gaps}

    prediction = validate_prediction(raw)
    claim_valid = 0
    claim_total = len(prediction.impacts)
    # Parse-time citation failures must stay fail-closed (PROTOCOL §9).
    if raw.get("citations_valid") is False:
        citations_valid = False
        citation_error = "citations_valid forced false by impact parser"
        if prediction.impacts:
            diagnoses = diagnose_prediction_citations(
                prediction.impacts, context=citation_context
            )
            summary = summarize_citation_validity(diagnoses)
            claim_valid = summary.claim_valid_count
            claim_total = summary.claim_total
    elif not prediction.impacts:
        # Zero-impact responses are not citation validation attempts.
        citations_valid = None
        citation_error = None
        claim_valid = 0
        claim_total = 0
    else:
        diagnoses = diagnose_prediction_citations(
            prediction.impacts, context=citation_context
        )
        summary = summarize_citation_validity(diagnoses)
        claim_valid = summary.claim_valid_count
        claim_total = summary.claim_total
        try:
            validate_prediction_citations(
                prediction.impacts, context=citation_context
            )
            citations_valid = True
            citation_error = None
        except CitationValidationError as exc:
            citations_valid = False
            citation_error = str(exc)

    raw_with_citations = {
        **raw,
        "citations_valid": citations_valid,
        "claim_citation_valid": claim_valid,
        "claim_citation_total": claim_total,
    }
    return ConfigARunResult(
        prediction=raw_with_citations,
        citations_valid=citations_valid,
        citation_error=citation_error,
        relationships_omitted=omitted,
        query_truncated=truncated,
        ask_run=ask_run,
        claim_citation_valid=claim_valid,
        claim_citation_total=claim_total,
    )


def _assert_ask_run_matches_pins(
    pinned_model_id: str, ask_run: dict[str, Any] | None
) -> None:
    """Fail closed when ask metadata reports a model other than the pin."""
    if not ask_run:
        return
    reported = ask_run.get("model")
    if reported is None:
        reported = ask_run.get("model_id")
    if reported is None:
        return
    reported_s = str(reported).strip()
    if reported_s and reported_s != pinned_model_id:
        raise ConfigARunnerError(
            f"ask run model {reported_s!r} does not match pins.model_id "
            f"{pinned_model_id!r}"
        )


def _assert_citation_context_matches(
    ctx: EvalRunContext, citation_context: CitationContext
) -> None:
    if citation_context.workspace_id != ctx.workspace_id:
        raise ConfigARunnerError(
            "citation_context.workspace_id must equal ctx.workspace_id"
        )
    if citation_context.project_id != ctx.project_id:
        raise ConfigARunnerError(
            "citation_context.project_id must equal ctx.project_id"
        )
    if citation_context.evidence_cutoff_at != ctx.evidence_cutoff_at:
        raise ConfigARunnerError(
            "citation_context.evidence_cutoff_at must equal ctx.evidence_cutoff_at"
        )


def _as_sequence(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _summarize(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "model_dump"):
        return str(value.model_dump())
    if isinstance(value, (list, tuple)):
        return str([_summarize(v) for v in value])
    return str(value)
