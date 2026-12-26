"""Evaluation-only oasdiff scoring overlay.

Rescores stored engine change identifiers with ``eval.compat.v2`` and an
independent structural documentation-only check. Production ADR 0021 mapping
is unchanged. Scenario identifiers are never used as classification answers.
"""

from __future__ import annotations

from typing import Any

from poc.oasdiff_eval_policy import POLICY_VERSION, classify_change_ids
from poc.structural_openapi import compare_openapi


def evaluation_classification(
    *,
    change_ids: list[str] | None,
    baseline: dict[str, Any] | None = None,
    candidate: dict[str, Any] | None = None,
    invalid_spec: bool = False,
) -> dict[str, Any]:
    """Classify one executed mutation from engine IDs and optional structure.

    Args:
        change_ids (list[str] | None): Stored oasdiff change identifiers.
        baseline (dict[str, Any] | None): Parsed baseline specification.
        candidate (dict[str, Any] | None): Parsed candidate specification.
        invalid_spec (bool): True when either specification failed validation.

    Returns:
        dict[str, Any]: Evaluation classification, binary flag, and evidence.
    """
    if invalid_spec:
        return {
            "classification": "unknown",
            "predicted_breaking": None,
            "binary_scored": False,
            "docs_only": False,
            "structural_change": False,
            "reason": "invalid_specification_fail_closed",
            "policy_version": POLICY_VERSION,
            "unknown": True,
        }
    structural: dict[str, Any] = {}
    docs_only = False
    unchanged = False
    structural_ids: list[str] = []
    if baseline is not None and candidate is not None:
        structural = compare_openapi(baseline, candidate)
        docs_only = bool(structural.get("docs_only"))
        unchanged = bool(structural.get("unchanged"))
        structural_ids = [str(item) for item in (structural.get("change_ids") or [])]
    ids = [str(item) for item in (change_ids or []) if str(item).strip()]
    classified = classify_change_ids(
        ids or structural_ids,
        docs_only=docs_only,
        unchanged=unchanged,
    )
    classification = str(classified.get("classification") or "unknown")
    predicted: bool | None
    if classification == "breaking":
        predicted = True
    elif classification == "non_breaking":
        predicted = False
    else:
        predicted = None
    return {
        "classification": classification,
        "predicted_breaking": predicted,
        "binary_scored": predicted is not None,
        "docs_only": docs_only,
        "structural_change": bool(structural_ids) or (baseline != candidate if baseline is not None and candidate is not None else False),
        "engine_change_ids": ids,
        "structural_change_ids": structural_ids,
        "reason": classified.get("reason"),
        "policy_version": POLICY_VERSION,
        "unknown": bool(classified.get("unknown")),
        "production_mapping": "adr_0021_unchanged",
    }


def binary_from_classification(classification: str) -> bool | None:
    """Map a compatibility classification to a binary breaking flag.

    Args:
        classification (str): ``breaking``, ``non_breaking``, or ``unknown``.

    Returns:
        bool | None: True for breaking, False for non-breaking, else ``None``.
    """
    if classification == "breaking":
        return True
    if classification == "non_breaking":
        return False
    return None


def score_binary(
    rows: list[dict[str, Any]],
    *,
    expected_key: str = "expected_breaking",
    predicted_key: str = "eval_predicted_breaking",
) -> dict[str, Any]:
    """Score binary breaking-change predictions on executed rows.

    Args:
        rows (list[dict[str, Any]]): Executed mutation records.
        expected_key (str): Expected boolean field.
        predicted_key (str): Predicted boolean field.

    Returns:
        dict[str, Any]: Confusion counts and F1. Unknown predictions count as
        false when the expected label is true, matching fail-closed scoring.
    """
    tp = fp = tn = fn = 0
    exact = 0
    for row in rows:
        expected = bool(row.get(expected_key))
        predicted = row.get(predicted_key)
        classification = str(row.get("eval_classification") or "")
        if predicted is True and expected:
            tp += 1
        elif predicted is True and not expected:
            fp += 1
        elif predicted is False and not expected:
            tn += 1
        elif expected:
            fn += 1
        if (expected and classification == "breaking") or (
            not expected and classification == "non_breaking"
        ):
            exact += 1
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    f1 = (
        (2 * precision * recall / (precision + recall))
        if precision is not None and recall is not None and (precision + recall)
        else None
    )
    sample = len(rows)
    accuracy = (tp + tn) / sample if sample else None
    return {
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "accuracy": accuracy,
        "exact_matches": exact,
        "sample_size": sample,
    }
