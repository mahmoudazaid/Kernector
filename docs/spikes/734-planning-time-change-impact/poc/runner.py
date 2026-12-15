"""Config A case runner — assemble + relationships + ask + citation validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from application.project.assemble_context import AssembleProjectContextRequest
from contracts.cases import FORBIDDEN_GT_KEYS
from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    validate_prediction_citations,
)
from contracts.eligibility import planning_snapshot_reconstructable
from contracts.freeze import validate_run_record_pins
from contracts.predictions import validate_prediction

from poc.eval_context import EvalRunContext
from poc.impact_reasoner import build_impact_query, run_impact_reasoning
from poc.relationship_filters import validate_relationship_filters


@dataclass(frozen=True)
class ConfigARunResult:
    """Validated prediction + citation / truncation provenance."""

    prediction: dict[str, Any]
    citations_valid: bool
    citation_error: str | None
    relationships_omitted: int = 0
    query_truncated: bool = False
    ask_run: dict[str, Any] | None = None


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
    shopnova_content: bool = False,
    max_input_length: int = 10_000,
) -> ConfigARunResult:
    """
    Execute Config A pipeline for one case.

    Never reads ground truth. ShopNova content requires evaluation authorization.
    Assemble/list call sites use product request shapes.
    """
    if shopnova_content and not ctx.shopnova_eval_authorized:
        raise ConfigARunnerError(
            "ShopNova evaluation is not authorized for Config A content runs"
        )

    pins = validate_run_record_pins(ctx.pins)

    present_gt = FORBIDDEN_GT_KEYS.intersection(planning_snapshot)
    if present_gt:
        raise ConfigARunnerError(
            f"planning snapshot must not include GT fields: {sorted(present_gt)}"
        )
    if not planning_snapshot_reconstructable(planning_snapshot):
        raise ConfigARunnerError("planning snapshot not reconstructable")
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
    limit = pins.raw.get("relationship_summary_limit")
    omitted = 0
    if limit is not None:
        limit_int = int(limit)
        if len(relationship_items) > limit_int:
            omitted = len(relationship_items) - limit_int
            relationship_items = relationship_items[:limit_int]

    assemble_summary = _summarize(assemble_bundle)
    relationship_summary = _summarize(relationship_items)
    query, truncated = build_impact_query(
        planning_snapshot=planning_snapshot,
        assemble_summary=assemble_summary,
        relationship_summary=relationship_summary,
        max_input_length=max_input_length,
    )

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

    prediction = validate_prediction(raw)
    try:
        validate_prediction_citations(prediction.impacts, context=citation_context)
        citations_valid = True
        citation_error = None
    except CitationValidationError as exc:
        citations_valid = False
        citation_error = str(exc)

    raw_with_citations = {**raw, "citations_valid": citations_valid}
    return ConfigARunResult(
        prediction=raw_with_citations,
        citations_valid=citations_valid,
        citation_error=citation_error,
        relationships_omitted=omitted,
        query_truncated=truncated,
        ask_run=ask_run,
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
