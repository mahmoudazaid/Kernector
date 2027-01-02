"""Config E runner — Config D evidence plus Config A ask and citations."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Callable

from application.project.assemble_context import AssembleProjectContextRequest
from contracts.citation_validation import CitationContext
from contracts.evaluation_modes import EvaluationMode, tag_result
from contracts.predictions import ImpactPrediction, validate_prediction

from poc.config_d.runner import (
    ConfigDRunnerError,
    format_oasdiff_evidence,
    run_config_d_case,
)
from poc.eval_context import EvalRunContext
from poc.runner import ConfigARunnerError, run_config_a_case


class ConfigERunnerError(ValueError):
    """Raised when Config E cannot produce a citation-valid hybrid result."""


@dataclass(frozen=True)
class ConfigERunResult:
    """Hybrid prediction plus Config D evidence and citation status."""

    prediction: ImpactPrediction
    contract_evidence: dict[str, Any]
    citations_valid: bool | None
    mode: str
    acceptance_grade: bool


def run_config_e_case(
    ctx: EvalRunContext,
    *,
    planning_snapshot: dict[str, Any],
    contract_id: str,
    baseline_bytes: bytes,
    candidate_bytes: bytes,
    d_pins: dict[str, Any],
    assemble_fn: Callable[[AssembleProjectContextRequest], Any],
    list_relationships_fn: Callable[..., Any],
    ask: Any,
    ask_request_factory: Any,
    citation_context: CitationContext,
    ingest_fn: Callable[..., dict[str, str]] | None = None,
    compare_fn: Callable[..., dict[str, Any]] | None = None,
    shopnova_content: bool = True,
    evaluation_mode: str = "exploratory",
) -> ConfigERunResult:
    """
    Execute Config E: oasdiff evidence, then Config A retrieval/ask/citations.

    Confirmed findings require citation validation. Modes are never mixed.

    Args:
        ctx (EvalRunContext): Trusted evaluation context with Config E pins.
        planning_snapshot (dict[str, Any]): Planning snapshot for Config A.
        contract_id (str): Same-contract identity for the revision pair.
        baseline_bytes (bytes): Baseline OpenAPI document.
        candidate_bytes (bytes): Candidate OpenAPI document.
        d_pins (dict[str, Any]): Promptless Config D pins.
        assemble_fn (Callable): Product assemble use case.
        list_relationships_fn (Callable): Product relationship list use case.
        ask (Any): AskKnowledge use case.
        ask_request_factory (Any): Factory for ask requests.
        citation_context (CitationContext): Citation validation context.
        ingest_fn (Callable | None): Optional Config D ingest seam.
        compare_fn (Callable | None): Optional Config D compare seam.
        shopnova_content (bool): Whether the case uses ShopNova content.
        evaluation_mode (str): ``exploratory`` or ``acceptance``.

    Returns:
        ConfigERunResult: Hybrid prediction and evidence.

    Raises:
        ConfigERunnerError: Missing D evidence, citation failure, or A/D errors.
    """
    if ctx.pins.get("config") != "E":
        raise ConfigERunnerError("Config E runner requires pins.config == 'E'")
    try:
        d_result = run_config_d_case(
            case_id=ctx.case_id,
            pins=d_pins,
            contract_id=contract_id,
            baseline_bytes=baseline_bytes,
            candidate_bytes=candidate_bytes,
            ingest_fn=ingest_fn,
            compare_fn=compare_fn,
            evaluation_mode=evaluation_mode,
        )
    except ConfigDRunnerError as exc:
        raise ConfigERunnerError(f"Config D evidence required: {exc}") from exc

    a_pins = dict(ctx.pins)
    a_pins["config"] = "A"
    a_ctx = replace(ctx, pins=a_pins)
    try:
        a_result = run_config_a_case(
            a_ctx,
            planning_snapshot=planning_snapshot,
            assemble_fn=assemble_fn,
            list_relationships_fn=list_relationships_fn,
            ask=ask,
            ask_request_factory=ask_request_factory,
            citation_context=citation_context,
            shopnova_content=shopnova_content,
            evaluation_mode=evaluation_mode,
            oasdiff_summary=format_oasdiff_evidence(d_result.contract_evidence),
        )
    except ConfigARunnerError as exc:
        raise ConfigERunnerError(str(exc)) from exc

    raw = dict(a_result.prediction)
    raw["config"] = "E"
    pins = dict(ctx.pins)
    raw["pins"] = pins
    gaps = list(raw.get("product_gaps") or [])
    finding_count = d_result.contract_evidence.get("finding_count")
    gaps.append(f"oasdiff_finding_count={finding_count}")
    raw["product_gaps"] = gaps
    prediction = validate_prediction(raw)

    if prediction.impacts and a_result.citations_valid is not True:
        raise ConfigERunnerError(
            "citation validation required for confirmed Config E findings"
        )

    tagged = tag_result(
        mode=EvaluationMode(evaluation_mode),
        measured=True,
        metrics={},
    )
    return ConfigERunResult(
        prediction=prediction,
        contract_evidence=dict(d_result.contract_evidence),
        citations_valid=a_result.citations_valid,
        mode=tagged["mode"],
        acceptance_grade=bool(tagged["acceptance_grade"]),
    )
