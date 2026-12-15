"""Config A case runner — assemble + relationships + ask + citation validation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from contracts.citation_validation import (
    CitationContext,
    CitationValidationError,
    validate_prediction_citations,
)
from contracts.predictions import validate_prediction

from poc.eval_context import EvalRunContext
from poc.impact_reasoner import build_impact_query, run_impact_reasoning
from poc.relationship_filters import validate_relationship_filters


@dataclass(frozen=True)
class ConfigARunResult:
    """Validated prediction + whether citations passed."""

    prediction: dict[str, Any]
    citations_valid: bool
    citation_error: str | None


class ConfigARunnerError(ValueError):
    """Raised for unauthorized ShopNova eval or non-reconstructable state."""


def run_config_a_case(
    ctx: EvalRunContext,
    *,
    planning_snapshot: dict[str, Any],
    assemble_fn: Callable[..., Any],
    list_relationships_fn: Callable[..., Any],
    ask: Any,
    ask_request_factory: Any,
    citation_context: CitationContext,
    relationship_filters: dict[str, str] | None = None,
    adapter_version: str = "0.1.0",
    shopnova_content: bool = False,
) -> ConfigARunResult:
    """
    Execute Config A pipeline for one case.

    Never reads ground truth. ShopNova content requires evaluation authorization.
    """
    if shopnova_content and not ctx.shopnova_eval_authorized:
        raise ConfigARunnerError(
            "ShopNova evaluation is not authorized for Config A content runs"
        )
    if not planning_snapshot.get("planning_revision_id"):
        raise ConfigARunnerError("planning snapshot not reconstructable")

    filters = validate_relationship_filters(relationship_filters)
    assemble_bundle = assemble_fn(
        workspace_id=ctx.workspace_id,
        project_id=ctx.project_id,
        caller=ctx.caller,
    )
    relationships = list_relationships_fn(
        workspace_id=ctx.workspace_id,
        project_id=ctx.project_id,
        filters=filters,
    )
    assemble_summary = _summarize(assemble_bundle)
    relationship_summary = _summarize(relationships)
    query = build_impact_query(
        planning_snapshot=planning_snapshot,
        assemble_summary=assemble_summary,
        relationship_summary=relationship_summary,
    )
    raw = run_impact_reasoning(
        ask,
        ask_request_factory=ask_request_factory,
        query=query,
        case_id=ctx.case_id,
        adapter_version=adapter_version,
        pins=ctx.pins,
    )
    prediction = validate_prediction(raw)
    try:
        validate_prediction_citations(prediction.impacts, context=citation_context)
    except CitationValidationError as exc:
        return ConfigARunResult(
            prediction=raw,
            citations_valid=False,
            citation_error=str(exc),
        )
    return ConfigARunResult(
        prediction=raw,
        citations_valid=True,
        citation_error=None,
    )


def _summarize(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "model_dump"):
        return str(value.model_dump())
    if isinstance(value, (list, tuple)):
        return str([_summarize(v) for v in value[:20]])
    return str(value)
