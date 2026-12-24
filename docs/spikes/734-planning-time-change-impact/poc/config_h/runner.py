"""Config H1/H2 runners — Graphify paths plus persisted oasdiff evidence."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

from application.project.assemble_context import AssembleProjectContextRequest
from contracts.citation_validation import CitationContext
from contracts.evaluation_modes import EvaluationMode, tag_result
from contracts.predictions import validate_prediction

from poc.config_b.runner import ConfigBRunnerError, run_config_b_case
from poc.config_c.runner import ConfigCRunnerError, run_config_c_case
from poc.config_d.runner import ConfigDRunnerError, run_config_d_case
from poc.eval_context import EvalRunContext
from poc.graphify_cli import GraphifyRetrieval


class ConfigHRunnerError(ValueError):
    """Raised when a combined H1/H2 evaluation case cannot run."""


@dataclass(frozen=True)
class ConfigHRunResult:
    """Combined prediction plus Graphify and oasdiff evidence."""

    prediction: dict[str, Any]
    contract_evidence: dict[str, Any]
    graphify_hit_count: int
    citations_valid: bool | None
    mode: str
    acceptance_grade: bool
    config: str
    rag_fallback_used: bool = False
    retrieval_probe: dict[str, Any] | None = None


def run_config_h1_case(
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
    graph_paths: Sequence[Any],
    graphify_bin: Any,
    graphify_query: str,
    ingest_fn: Callable[..., dict[str, str]] | None = None,
    compare_fn: Callable[..., dict[str, Any]] | None = None,
    shopnova_content: bool = True,
    evaluation_mode: str = "exploratory",
    retrieve_fn: Callable[..., GraphifyRetrieval] | None = None,
) -> ConfigHRunResult:
    """
    Execute H1: RAG + Graphify + persisted oasdiff evidence.

    Args:
        ctx (EvalRunContext): Context with Config H1 pins.
        planning_snapshot (dict[str, Any]): Planning snapshot.
        contract_id (str): Same-contract identity.
        baseline_bytes (bytes): Baseline OpenAPI bytes.
        candidate_bytes (bytes): Candidate OpenAPI bytes.
        d_pins (dict[str, Any]): Promptless Config D pins.
        assemble_fn (Callable): Product assemble use case.
        list_relationships_fn (Callable): Relationship list use case.
        ask (Any): AskKnowledge use case.
        ask_request_factory (Any): Ask request factory.
        citation_context (CitationContext): Citation validation context.
        graph_paths (Sequence): Graphify graphs.
        graphify_bin (Any): Graphify executable.
        graphify_query (str): Graphify query.
        ingest_fn (Callable | None): Optional D ingest seam.
        compare_fn (Callable | None): Optional D compare seam.
        shopnova_content (bool): ShopNova authorization flag.
        evaluation_mode (str): Evaluation mode.
        retrieve_fn (Callable | None): Optional Graphify retrieval seam.

    Returns:
        ConfigHRunResult: Combined H1 result.

    Raises:
        ConfigHRunnerError: Missing D evidence or B/Graphify failure.
    """
    return _run_combined(
        ctx,
        expected_config="H1",
        inner="B",
        planning_snapshot=planning_snapshot,
        contract_id=contract_id,
        baseline_bytes=baseline_bytes,
        candidate_bytes=candidate_bytes,
        d_pins=d_pins,
        assemble_fn=assemble_fn,
        list_relationships_fn=list_relationships_fn,
        ask=ask,
        ask_request_factory=ask_request_factory,
        citation_context=citation_context,
        graph_paths=graph_paths,
        graphify_bin=graphify_bin,
        graphify_query=graphify_query,
        ingest_fn=ingest_fn,
        compare_fn=compare_fn,
        shopnova_content=shopnova_content,
        evaluation_mode=evaluation_mode,
        retrieve_fn=retrieve_fn,
    )


def run_config_h2_case(
    ctx: EvalRunContext,
    *,
    planning_snapshot: dict[str, Any],
    contract_id: str,
    baseline_bytes: bytes,
    candidate_bytes: bytes,
    d_pins: dict[str, Any],
    ask: Any,
    ask_request_factory: Any,
    citation_context: CitationContext,
    graph_paths: Sequence[Any],
    graphify_bin: Any,
    graphify_query: str,
    ingest_fn: Callable[..., dict[str, str]] | None = None,
    compare_fn: Callable[..., dict[str, Any]] | None = None,
    shopnova_content: bool = True,
    evaluation_mode: str = "exploratory",
    retrieve_fn: Callable[..., GraphifyRetrieval] | None = None,
    ask_factory: Callable[..., Any] | None = None,
) -> ConfigHRunResult:
    """
    Execute H2: Graphify-primary retrieval plus persisted oasdiff evidence.

    Args:
        ctx (EvalRunContext): Context with Config H2 pins.
        planning_snapshot (dict[str, Any]): Planning snapshot.
        contract_id (str): Same-contract identity.
        baseline_bytes (bytes): Baseline OpenAPI bytes.
        candidate_bytes (bytes): Candidate OpenAPI bytes.
        d_pins (dict[str, Any]): Promptless Config D pins.
        ask (Any): AskKnowledge use case.
        ask_request_factory (Any): Ask request factory.
        citation_context (CitationContext): Citation validation context.
        graph_paths (Sequence): Graphify graphs.
        graphify_bin (Any): Graphify executable.
        graphify_query (str): Graphify query.
        ingest_fn (Callable | None): Optional D ingest seam.
        compare_fn (Callable | None): Optional D compare seam.
        shopnova_content (bool): ShopNova authorization flag.
        evaluation_mode (str): Evaluation mode.
        retrieve_fn (Callable | None): Optional Graphify retrieval seam.
        ask_factory (Callable | None): Graphify-only ask factory for Config C isolation.

    Returns:
        ConfigHRunResult: Combined H2 result.

    Raises:
        ConfigHRunnerError: Missing D evidence or C/Graphify failure.
    """
    return _run_combined(
        ctx,
        expected_config="H2",
        inner="C",
        planning_snapshot=planning_snapshot,
        contract_id=contract_id,
        baseline_bytes=baseline_bytes,
        candidate_bytes=candidate_bytes,
        d_pins=d_pins,
        assemble_fn=None,
        list_relationships_fn=None,
        ask=ask,
        ask_request_factory=ask_request_factory,
        citation_context=citation_context,
        graph_paths=graph_paths,
        graphify_bin=graphify_bin,
        graphify_query=graphify_query,
        ingest_fn=ingest_fn,
        compare_fn=compare_fn,
        shopnova_content=shopnova_content,
        evaluation_mode=evaluation_mode,
        retrieve_fn=retrieve_fn,
        ask_factory=ask_factory,
    )


def _run_combined(
    ctx: EvalRunContext,
    *,
    expected_config: str,
    inner: str,
    planning_snapshot: dict[str, Any],
    contract_id: str,
    baseline_bytes: bytes,
    candidate_bytes: bytes,
    d_pins: dict[str, Any],
    assemble_fn: Callable[..., Any] | None,
    list_relationships_fn: Callable[..., Any] | None,
    ask: Any,
    ask_request_factory: Any,
    citation_context: CitationContext,
    graph_paths: Sequence[Any],
    graphify_bin: Any,
    graphify_query: str,
    ingest_fn: Callable[..., dict[str, str]] | None,
    compare_fn: Callable[..., dict[str, Any]] | None,
    shopnova_content: bool,
    evaluation_mode: str,
    retrieve_fn: Callable[..., GraphifyRetrieval] | None,
    ask_factory: Callable[..., Any] | None = None,
) -> ConfigHRunResult:
    if ctx.pins.get("config") != expected_config:
        raise ConfigHRunnerError(
            f"Config {expected_config} runner requires pins.config == {expected_config!r}"
        )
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
        raise ConfigHRunnerError(f"Config D evidence required: {exc}") from exc

    inner_pins = dict(ctx.pins)
    inner_pins["config"] = inner
    inner_ctx = EvalRunContext(
        workspace_id=ctx.workspace_id,
        project_id=ctx.project_id,
        caller=ctx.caller,
        evidence_cutoff_at=ctx.evidence_cutoff_at,
        case_id=ctx.case_id,
        source_id=ctx.source_id,
        query=ctx.query,
        pins=inner_pins,
        index_root=ctx.index_root,
        shopnova_eval_authorized=ctx.shopnova_eval_authorized,
    )
    try:
        if inner == "B":
            inner_result = run_config_b_case(
                inner_ctx,
                planning_snapshot=planning_snapshot,
                assemble_fn=assemble_fn,  # type: ignore[arg-type]
                list_relationships_fn=list_relationships_fn,  # type: ignore[arg-type]
                ask=ask,
                ask_request_factory=ask_request_factory,
                citation_context=citation_context,
                graph_paths=graph_paths,
                graphify_bin=graphify_bin,
                graphify_query=graphify_query,
                shopnova_content=shopnova_content,
                evaluation_mode=evaluation_mode,
                retrieve_fn=retrieve_fn,
            )
            hit_count = len(inner_result.graphify.hits)
        else:
            inner_result = run_config_c_case(
                inner_ctx,
                planning_snapshot=planning_snapshot,
                ask=ask,
                ask_request_factory=ask_request_factory,
                citation_context=citation_context,
                graph_paths=graph_paths,
                graphify_bin=graphify_bin,
                graphify_query=graphify_query,
                shopnova_content=shopnova_content,
                evaluation_mode=evaluation_mode,
                retrieve_fn=retrieve_fn,
                ask_factory=ask_factory,
            )
            hit_count = 0 if inner_result.graphify is None else len(inner_result.graphify.hits)
    except (ConfigBRunnerError, ConfigCRunnerError) as exc:
        raise ConfigHRunnerError(str(exc)) from exc

    raw = dict(inner_result.prediction)
    raw["config"] = expected_config
    raw["pins"] = dict(ctx.pins)
    gaps = list(raw.get("product_gaps") or [])
    finding_count = d_result.contract_evidence.get("finding_count")
    gaps.append(f"oasdiff_finding_count={finding_count}")
    raw["product_gaps"] = gaps
    prediction = validate_prediction(raw)
    if prediction.impacts and inner_result.citations_valid is not True:
        raise ConfigHRunnerError(
            f"citation validation required for confirmed Config {expected_config} findings"
        )
    tagged = tag_result(mode=EvaluationMode(evaluation_mode), measured=True, metrics={})
    probe = getattr(inner_result, "retrieval_probe", None)
    probe_payload = None
    if probe is not None:
        probe_payload = {
            "retriever_class": getattr(probe, "retriever_class", ""),
            "vector_store_calls": getattr(probe, "vector_store_calls", None),
            "embedder_calls": getattr(probe, "embedder_calls", None),
            "rewriter_calls": getattr(probe, "rewriter_calls", None),
            "chat_calls": getattr(probe, "chat_calls", None),
            "generation_hit_count": len(getattr(probe, "generation_hit_ids", []) or []),
        }
    return ConfigHRunResult(
        prediction=raw,
        contract_evidence=dict(d_result.contract_evidence),
        graphify_hit_count=hit_count,
        citations_valid=inner_result.citations_valid,
        mode=tagged["mode"],
        acceptance_grade=bool(tagged["acceptance_grade"]),
        config=expected_config,
        rag_fallback_used=bool(getattr(inner_result, "rag_fallback_used", False)),
        retrieval_probe=probe_payload,
    )
