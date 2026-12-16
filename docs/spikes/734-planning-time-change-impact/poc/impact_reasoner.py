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
) -> tuple[str, bool]:
    """
    Compose the user query for impact identification (not GT).

    Truncates summaries so the full query fits ``max_input_length``.
    Returns ``(query, truncated)``.
    """
    header = (
        "Identify planning-time change impacts with evidence citations.\n"
        "Return JSON with keys: impacts, abstained_dimensions, "
        "unsupported_dimensions, no_impact, product_gaps.\n"
        f"Planning snapshot: {json.dumps(planning_snapshot, sort_keys=True)}\n"
    )
    suffix_template = "Assemble context: {assemble}\nRelationships: {rels}\n"
    # Reserve room for labels + headers.
    budget = max_input_length - len(header) - len(
        suffix_template.format(assemble="", rels="")
    )
    truncated = False
    assemble = assemble_summary
    rels = relationship_summary
    if budget < 0:
        # Header alone exceeds limit — hard truncate header path.
        query = header[:max_input_length]
        return query, True

    combined_len = len(assemble) + len(rels)
    if combined_len > budget:
        truncated = True
        # Prefer keeping planning snapshot; shrink assemble/rels proportionally.
        if combined_len == 0:
            assemble, rels = "", ""
        else:
            assemble_share = max(0, int(budget * (len(assemble) / combined_len)))
            rels_share = max(0, budget - assemble_share)
            assemble = assemble[:assemble_share]
            rels = rels[:rels_share]

    query = header + suffix_template.format(assemble=assemble, rels=rels)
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
        "config": "A",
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
            "config": "A",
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
