"""AI impact reasoning via existing AskKnowledge entrypoint."""

from __future__ import annotations

import json
import re
from typing import Any, Protocol

from application.errors import InputRejectedError
from application.grounded_rag_policy import INSUFFICIENT_KNOWLEDGE_ANSWER
from contracts.cases import CORE_DIMENSIONS
from contracts.predictions import PredictionContractError, validate_prediction

from poc.prompts import IMPACT_PROMPT_KEY


class AskExecutor(Protocol):
    """Minimal ask surface matching AskKnowledge.execute."""

    def execute(self, request: Any, settings: Any = None) -> Any: ...


class ImpactReasonerError(ValueError):
    """Raised when the reasoner output cannot form a valid prediction."""


_JSON_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def build_impact_query(
    *,
    planning_snapshot: dict[str, Any],
    assemble_summary: str,
    relationship_summary: str,
    max_input_length: int = 10_000,
    assemble_budget_share: float | None = None,
    relationship_budget_share: float | None = None,
    graphify_summary: str | None = None,
    graphify_budget_share: float | None = None,
    citation_catalog: str | None = None,
    oasdiff_summary: str | None = None,
) -> tuple[str, bool]:
    """
    Compose the user query for impact identification (not GT).

    Truncates summaries so the full query fits ``max_input_length``.
    When budget shares are provided, allocate those fractions of the remaining
    character budget independently (whole-string truncation only; callers should
    pre-bound Graphify evidence with ``select_graphify_evidence``).
    Graphify may use a dedicated lane via ``graphify_summary`` /
    ``graphify_budget_share`` so it does not compete inside assemble text.
    ``citation_catalog`` restates validator support rules for visible IDs.
    ``oasdiff_summary`` is included in the header so Config E/H models
    receive persisted contract-diff findings.
    Returns ``(query, truncated)``.
    """
    catalog_body = (citation_catalog or "").strip()
    catalog_block = ""
    if catalog_body:
        catalog_block = (
            "Citation support catalog:\n"
            f"{catalog_body}\n"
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
        + (
            f"oasdiff evidence: {oasdiff_summary.strip()}\n"
            if (oasdiff_summary or "").strip()
            else ""
        )
    )
    graphify_text = graphify_summary or ""
    suffix_template = (
        "Assemble context: {assemble}\nRelationships: {rels}\n"
        "Graphify evidence: {graphify}\n"
    )
    # Reserve room for labels + headers.
    budget = max_input_length - len(header) - len(
        suffix_template.format(assemble="", rels="", graphify="")
    )
    truncated = False
    assemble = assemble_summary
    rels = relationship_summary
    graphify = graphify_text
    if budget < 0:
        # Header alone exceeds limit — hard truncate header path.
        query = header[:max_input_length]
        return query, True

    shares_requested = (
        assemble_budget_share is not None
        or relationship_budget_share is not None
        or graphify_budget_share is not None
    )
    if shares_requested:
        a_share = (
            assemble_budget_share
            if assemble_budget_share is not None
            else 0.5
        )
        r_share = (
            relationship_budget_share
            if relationship_budget_share is not None
            else 0.3
        )
        g_share = (
            graphify_budget_share
            if graphify_budget_share is not None
            else (0.2 if graphify_text else 0.0)
        )
        total = a_share + r_share + g_share
        if total <= 0:
            a_share, r_share, g_share = 0.5, 0.3, 0.2
            total = 1.0
        assemble_cap = max(0, int(budget * (a_share / total)))
        rels_cap = max(0, int(budget * (r_share / total)))
        graphify_cap = max(0, budget - assemble_cap - rels_cap)
        if len(assemble) > assemble_cap:
            truncated = True
            assemble = assemble[:assemble_cap]
        if len(rels) > rels_cap:
            truncated = True
            rels = rels[:rels_cap]
        if len(graphify) > graphify_cap:
            truncated = True
            graphify = graphify[:graphify_cap]
    else:
        combined_len = len(assemble) + len(rels) + len(graphify)
        if combined_len > budget:
            truncated = True
            # Prefer keeping planning snapshot; shrink sections proportionally.
            if combined_len == 0:
                assemble, rels, graphify = "", "", ""
            else:
                assemble_share = max(0, int(budget * (len(assemble) / combined_len)))
                rels_share = max(0, int(budget * (len(rels) / combined_len)))
                graphify_share = max(0, budget - assemble_share - rels_share)
                assemble = assemble[:assemble_share]
                rels = rels[:rels_share]
                graphify = graphify[:graphify_share]

    query = header + suffix_template.format(
        assemble=assemble, rels=rels, graphify=graphify
    )
    if len(query) > max_input_length:
        truncated = True
        query = query[:max_input_length]
    return query, truncated


def _abstain_all_prediction(
    *,
    case_id: str,
    adapter_version: str,
    pins: dict[str, Any],
    product_gaps: list[str],
) -> dict[str, Any]:
    raw = {
        "case_id": case_id,
        "config": str(pins.get("config") or "A"),
        "adapter_version": adapter_version,
        "pins": pins,
        "impacts": [],
        "abstained_dimensions": sorted(CORE_DIMENSIONS),
        "unsupported_dimensions": [],
        "no_impact": False,
        "product_gaps": product_gaps,
        # No claims requiring citations → NOT_APPLICABLE (not a success).
        "citations_valid": None,
    }
    validate_prediction(raw)
    return raw


def _citation_missing_from_impacts(impacts: Any) -> bool:
    """True when any impact object has missing or empty evidence_refs."""
    if not isinstance(impacts, list):
        return False
    for item in impacts:
        if not isinstance(item, dict):
            continue
        refs = item.get("evidence_refs")
        if not isinstance(refs, list) or not refs:
            return True
    return False


def _invalid_model_answer_prediction(
    *,
    case_id: str,
    adapter_version: str,
    pins: dict[str, Any],
    rejected_answer: str,
    product_gaps: list[str],
    citations_valid: bool = False,
) -> dict[str, Any]:
    raw = _abstain_all_prediction(
        case_id=case_id,
        adapter_version=adapter_version,
        pins=pins,
        product_gaps=product_gaps,
    )
    raw = {
        **raw,
        "citations_valid": citations_valid,
        "rejected_answer": rejected_answer,
    }
    validate_prediction(raw)
    return raw


def parse_impact_answer(
    answer: str,
    *,
    case_id: str,
    adapter_version: str,
    pins: dict[str, Any],
) -> dict[str, Any]:
    """Parse model answer into a prediction dict and validate."""
    text = (answer or "").strip()
    if text == INSUFFICIENT_KNOWLEDGE_ANSWER:
        return _abstain_all_prediction(
            case_id=case_id,
            adapter_version=adapter_version,
            pins=pins,
            product_gaps=["insufficient_knowledge"],
        )

    payload: dict[str, Any] | None = None
    try:
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            match = _JSON_FENCE.search(text)
            if match:
                payload = json.loads(match.group(1))
        if not isinstance(payload, dict):
            raise ImpactReasonerError("impact reasoner did not return JSON object")

        raw = {
            "case_id": case_id,
            "config": str(pins.get("config") or "A"),
            "adapter_version": adapter_version,
            "pins": pins,
            "impacts": payload.get("impacts", []),
            "abstained_dimensions": payload.get("abstained_dimensions", []),
            "unsupported_dimensions": payload.get("unsupported_dimensions", []),
            "no_impact": payload.get("no_impact", False),
            "product_gaps": payload.get("product_gaps", []),
        }
        try:
            validate_prediction(raw)
        except PredictionContractError as exc:
            if _citation_missing_from_impacts(raw.get("impacts")) or (
                "evidence_refs" in str(exc)
            ):
                return _invalid_model_answer_prediction(
                    case_id=case_id,
                    adapter_version=adapter_version,
                    pins=pins,
                    rejected_answer=text,
                    product_gaps=["missing_evidence_refs"],
                    citations_valid=False,
                )
            # Rejected payload with uncited impacts → False; otherwise N/A.
            citations_valid = (
                False
                if _citation_missing_from_impacts(raw.get("impacts"))
                else None
            )
            return _invalid_model_answer_prediction(
                case_id=case_id,
                adapter_version=adapter_version,
                pins=pins,
                rejected_answer=text,
                product_gaps=["invalid_model_answer"],
                citations_valid=citations_valid,
            )
        return raw
    except (json.JSONDecodeError, ValueError, ImpactReasonerError, TypeError):
        # Unparseable / non-contract ValueError (e.g. float("high") on confidence)
        # still fail-closed when any impact lacked evidence_refs.
        citations_valid = (
            False
            if isinstance(payload, dict)
            and _citation_missing_from_impacts(payload.get("impacts"))
            else None
        )
        return _invalid_model_answer_prediction(
            case_id=case_id,
            adapter_version=adapter_version,
            pins=pins,
            rejected_answer=text,
            product_gaps=["invalid_model_answer"],
            citations_valid=citations_valid,
        )


def _extract_run(response: Any) -> dict[str, Any] | None:
    run = getattr(response, "run", None)
    if run is None and isinstance(response, dict):
        run = response.get("run")
    if run is None:
        return None
    if hasattr(run, "model_dump"):
        payload = dict(run.model_dump())
        if "usage" not in payload and hasattr(run, "usage"):
            payload["usage"] = getattr(run, "usage")
        return payload
    if isinstance(run, dict):
        return dict(run)
    outcome = getattr(run, "outcome", None)
    return {
        "outcome": outcome,
        "model": getattr(run, "model", None),
        "latency_ms": getattr(run, "latency_ms", None),
        "usage": getattr(run, "usage", None),
    }


def run_impact_reasoning(
    ask: AskExecutor,
    *,
    ask_request_factory: Any,
    query: str,
    case_id: str,
    adapter_version: str,
    pins: dict[str, Any],
    prompt_key: str = IMPACT_PROMPT_KEY,
    settings: dict[str, Any] | None = None,
    retrieval_limit: int | None = None,
    max_input_length: int = 10_000,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """
    Call existing ask entrypoint and parse structured impacts.

    ``ask`` should be ``AskKnowledge`` from ``build_ask_knowledge``.
    Returns ``(prediction_dict, ask_run_metadata)``.
    """
    if len(query) > max_input_length:
        query = query[:max_input_length]

    factory_kwargs: dict[str, Any] = {
        "query": query,
        "prompt_key": prompt_key,
    }
    if retrieval_limit is not None:
        factory_kwargs["retrieval_limit"] = retrieval_limit

    request = ask_request_factory(**factory_kwargs)
    try:
        response = ask.execute(request, settings=settings)
    except InputRejectedError:
        return (
            _abstain_all_prediction(
                case_id=case_id,
                adapter_version=adapter_version,
                pins=pins,
                product_gaps=["input_rejected"],
            ),
            {"outcome": "input_rejected"},
        )

    ask_run = _extract_run(response)
    outcome = None
    if ask_run is not None:
        outcome = ask_run.get("outcome")
    if outcome is None:
        run_obj = getattr(response, "run", None)
        outcome = getattr(run_obj, "outcome", None) if run_obj is not None else None

    answer = getattr(response, "answer", None)
    if answer is None and isinstance(response, dict):
        answer = response.get("answer", "")

    if outcome == "insufficient" or str(answer or "") == INSUFFICIENT_KNOWLEDGE_ANSWER:
        return (
            _abstain_all_prediction(
                case_id=case_id,
                adapter_version=adapter_version,
                pins=pins,
                product_gaps=["insufficient_knowledge"],
            ),
            ask_run,
        )

    return (
        parse_impact_answer(
            str(answer or ""),
            case_id=case_id,
            adapter_version=adapter_version,
            pins=pins,
        ),
        ask_run,
    )
