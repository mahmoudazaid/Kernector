"""Kernector-owned scorers for spike workloads B and C (and gold compare for A)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def score_rag_against_gold(
    case_id: str,
    metric_scores: Mapping[str, float],
    gold: Mapping[str, Any],
) -> list[tuple[str, float, str | None]]:
    """Return (metric_name, value, comment) including agreement deltas."""
    cases = {c["case_id"]: c for c in gold["cases"]}
    human = cases[case_id]["scores"]
    out: list[tuple[str, float, str | None]] = []
    for name, value in metric_scores.items():
        out.append((name, float(value), None))
        if name in human:
            delta = abs(float(value) - float(human[name]))
            out.append(
                (
                    f"{name}__human_delta",
                    delta,
                    f"human={human[name]}",
                )
            )
    return out


def score_test_design(
    draft: Mapping[str, Any],
    generated_cases: Sequence[Mapping[str, Any]],
    gold: Mapping[str, Any],
) -> dict[str, float]:
    required = set(gold["required_candidate_ids"])
    selected = {
        c["id"]
        for c in draft.get("candidates", [])
        if c.get("selected")
    }
    generated_ids = {c.get("candidate_id") for c in generated_cases}
    true_pos = len(required & selected)
    recall = true_pos / len(required) if required else 0.0
    precision = true_pos / len(selected) if selected else 0.0
    fields = list(gold["required_case_fields"])
    field_ok = 0
    for case in generated_cases:
        if all(case.get(f) not in (None, "", []) for f in fields):
            field_ok += 1
    field_rate = field_ok / len(generated_cases) if generated_cases else 0.0
    coverage = len(required & generated_ids) / len(required) if required else 0.0
    return {
        "candidate_recall": recall,
        "candidate_precision": precision,
        "required_field_rate": field_rate,
        "generated_coverage": coverage,
    }


def score_routing(
    decisions: Sequence[Mapping[str, Any]],
    gold: Mapping[str, Any],
) -> dict[str, float]:
    by_id = {c["id"]: c for c in gold["cases"]}
    if not decisions:
        return {"routing_accuracy": 0.0}
    correct = 0
    for decision in decisions:
        expected = by_id[decision["id"]]
        if (
            decision.get("kind") == expected["expected_kind"]
            and decision.get("reason") == expected["expected_reason"]
        ):
            correct += 1
    return {"routing_accuracy": correct / len(decisions)}
