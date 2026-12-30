"""Exploratory outcome classification for #734 Config A metrics.

Separates AI execution success from citation validity and abstention so
zero-impact responses are not counted as successful citation validation.
"""

from __future__ import annotations

from typing import Any


def classify_case_outcome(record: dict[str, Any]) -> str:
    """
    Return one exclusive outcome label for a case result record.

    Labels:
    - execution_failure
    - invalid_model_response
    - citation_validation_failure
    - valid_prediction_with_impacts
    - legitimate_abstention
    - valid_model_response_zero_impact
    - successful_ai_execution (fallback when status ok but unclassified)
    """
    if record.get("execution_failure") or record.get("status") in {
        "runner_error",
        "execution_failure",
    }:
        return "execution_failure"

    prediction = record.get("prediction") or {}
    gaps = prediction.get("product_gaps") or record.get("product_gaps") or []
    gap_names = {
        g if isinstance(g, str) else (g.get("gap") or g.get("description") or "")
        for g in gaps
    }
    if "invalid_model_answer" in gap_names or "missing_evidence_refs" in gap_names:
        return "invalid_model_response"

    impacts = prediction.get("impacts") or []
    impact_count = int(record.get("impact_count") or len(impacts) or 0)
    citations_valid = record.get("citations_valid")
    if citations_valid is None and "citations_valid" in prediction:
        citations_valid = prediction.get("citations_valid")

    if impact_count > 0 and citations_valid is False:
        return "citation_validation_failure"
    if impact_count > 0 and citations_valid is True:
        return "valid_prediction_with_impacts"

    if "insufficient_knowledge" in gap_names:
        return "legitimate_abstention"
    if impact_count == 0:
        # Zero claims → citation validity must be N/A; still a valid empty response.
        return "legitimate_abstention"

    return "successful_ai_execution"


def summarize_outcomes(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate case/claim citation metrics with explicit numerators."""
    labels = [classify_case_outcome(c) for c in cases]
    claim_valid = sum(int(c.get("claim_citation_valid") or 0) for c in cases)
    claim_total = sum(int(c.get("claim_citation_total") or 0) for c in cases)
    case_cite_applicable = [
        c
        for c in cases
        if c.get("citations_valid") is True or c.get("citations_valid") is False
    ]
    case_cite_valid = sum(
        1 for c in case_cite_applicable if c.get("citations_valid") is True
    )
    return {
        "case_count": len(cases),
        "successful_ai_execution": sum(
            1
            for c in cases
            if c.get("status") == "ok"
            and not c.get("execution_failure")
            and (c.get("ask_run") or {}).get("outcome") in (None, "success")
        ),
        "valid_model_response": sum(
            1
            for label in labels
            if label
            not in {
                "execution_failure",
                "invalid_model_response",
            }
        ),
        "valid_prediction_with_impacts": labels.count("valid_prediction_with_impacts"),
        "legitimate_abstention": labels.count("legitimate_abstention"),
        "invalid_model_response": labels.count("invalid_model_response"),
        "citation_validation_failure": labels.count("citation_validation_failure"),
        "execution_failure": labels.count("execution_failure"),
        "total_impacts": sum(int(c.get("impact_count") or 0) for c in cases),
        "claim_citation_valid": claim_valid,
        "claim_citation_total": claim_total,
        "case_citation_valid": case_cite_valid,
        "case_citation_applicable": len(case_cite_applicable),
        "citations_valid_true": sum(
            1 for c in cases if c.get("citations_valid") is True
        ),
        "citations_not_applicable": sum(
            1 for c in cases if c.get("citations_valid") is None
        ),
    }
