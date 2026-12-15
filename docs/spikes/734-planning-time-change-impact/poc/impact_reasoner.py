"""AI impact reasoning via existing AskKnowledge entrypoint."""

from __future__ import annotations

import json
import re
from typing import Any, Protocol

from contracts.predictions import validate_prediction


IMPACT_PROMPT_KEY = "spike734_impact_identification"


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
) -> str:
    """Compose the user query for impact identification (not GT)."""
    return (
        "Identify planning-time change impacts with evidence citations.\n"
        "Return JSON with keys: impacts, abstained_dimensions, "
        "unsupported_dimensions, no_impact, product_gaps.\n"
        f"Planning snapshot: {json.dumps(planning_snapshot, sort_keys=True)}\n"
        f"Assemble context: {assemble_summary}\n"
        f"Relationships: {relationship_summary}\n"
    )


def parse_impact_answer(
    answer: str,
    *,
    case_id: str,
    adapter_version: str,
    pins: dict[str, Any],
) -> dict[str, Any]:
    """Parse model answer into a prediction dict and validate."""
    text = (answer or "").strip()
    payload: dict[str, Any] | None = None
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
    validate_prediction(raw)
    return raw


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
) -> dict[str, Any]:
    """
    Call existing ask entrypoint and parse structured impacts.

    ``ask`` should be ``AskKnowledge`` from ``build_ask_knowledge``.
    """
    request = ask_request_factory(query=query, prompt_key=prompt_key)
    response = ask.execute(request, settings=settings)
    answer = getattr(response, "answer", None)
    if answer is None and isinstance(response, dict):
        answer = response.get("answer", "")
    return parse_impact_answer(
        str(answer or ""),
        case_id=case_id,
        adapter_version=adapter_version,
        pins=pins,
    )
