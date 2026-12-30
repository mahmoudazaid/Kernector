"""Aggregate Config A exploratory phase metrics for the #734 dashboard.

Loads saved result JSON files and reports comparable columns without
inventing Precision/Recall/F1 or silently filling missing values with zero.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from contracts.outcomes import summarize_outcomes

PHASE_FILES: tuple[tuple[str, str], ...] = (
    ("original", "config_a_exploratory_results.json"),
    ("replay_after_fix", "config_a_citation_replay_results.json"),
    ("rerun_50doc", "config_a_stage1_50doc_results.json"),
    ("rerun_589doc", "config_a_stage2_589doc_5case_results.json"),
    ("run_30case", "config_a_stage2_589doc_30case_results.json"),
)

PHASE_LABELS: dict[str, str] = {
    "original": "Original",
    "replay_after_fix": "Replay after fix",
    "rerun_50doc": "50-doc rerun",
    "rerun_589doc": "589-doc rerun",
    "run_30case": "30-case run",
}


def _percentile(sorted_vals: list[float], p: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    rank = (len(sorted_vals) - 1) * p
    lo = int(math.floor(rank))
    hi = int(math.ceil(rank))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = rank - lo
    return float(sorted_vals[lo] * (1 - frac) + sorted_vals[hi] * frac)


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def metrics_from_results(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Derive phase metrics; missing payload → all nulls (never zero-filled)."""
    empty = {
        "available": False,
        "case_count": None,
        "indexed_documents": None,
        "successful_ai_execution_rate": None,
        "valid_model_response_rate": None,
        "total_predicted_impacts": None,
        "structurally_valid_citations": None,
        "unsupported_citations": None,
        "claim_citation_validity": None,
        "case_citation_validity": None,
        "abstention_rate": None,
        "invalid_model_response_rate": None,
        "retrieval_coverage": None,
        "avg_latency_ms": None,
        "p95_latency_ms": None,
        "total_tokens": None,
        "actual_cost_usd": None,
        "outcome_breakdown": None,
        "numerators": None,
    }
    if not payload:
        return empty

    cases = list(payload.get("cases") or [])
    summary = dict(payload.get("summary") or {})
    # Prefer recomputed outcomes when cases carry enough fields.
    recomputed = summarize_outcomes(cases) if cases else {}
    for key, value in recomputed.items():
        summary.setdefault(key, value)

    case_count = int(summary.get("case_count") or len(cases) or 0) or None
    successful = summary.get("successful_ai_execution")
    if successful is None:
        successful = summary.get("ok")
    valid_model = summary.get("valid_model_response")
    invalid_model = summary.get("invalid_model_response")
    abstention = summary.get("legitimate_abstention")
    claim_valid = summary.get("claim_citation_valid")
    claim_total = summary.get("claim_citation_total")
    case_cite_valid = summary.get("case_citation_valid")
    case_cite_app = summary.get("case_citation_applicable")
    total_impacts = summary.get("total_impacts")

    def _rate(num: Any, den: Any) -> str | None:
        if num is None or den is None or not den:
            return None
        return f"{int(num)}/{int(den)}"

    latencies = [
        float(c["latency_ms"])
        for c in cases
        if isinstance(c.get("latency_ms"), (int, float))
    ]
    latencies.sort()
    tokens = 0
    cost_sum = 0.0
    cost_seen = False
    for case in cases:
        usage = ((case.get("ask_run") or {}).get("usage")) or {}
        if isinstance(usage.get("total_tokens"), int):
            tokens += usage["total_tokens"]
        if usage.get("cost") is not None:
            cost_seen = True
            cost_sum += float(usage["cost"])

    index = payload.get("index") or {}
    indexed = index.get("indexed_documents")
    requested = index.get("requested_documents") or indexed
    retrieval_coverage = None
    if isinstance(indexed, int) and isinstance(requested, int) and requested:
        retrieval_coverage = f"{indexed}/{requested}"

    outcome_breakdown = {
        "successful_ai_execution": successful,
        "valid_model_response": valid_model,
        "valid_prediction_with_impacts": summary.get("valid_prediction_with_impacts"),
        "legitimate_abstention": abstention,
        "invalid_model_response": invalid_model,
        "citation_validation_failure": summary.get("citation_validation_failure"),
        "execution_failure": summary.get("execution_failure")
        or summary.get("execution_failures"),
    }

    unsupported = None
    if claim_valid is not None and claim_total is not None:
        unsupported = int(claim_total) - int(claim_valid)

    return {
        "available": True,
        "case_count": case_count,
        "indexed_documents": indexed,
        "successful_ai_execution_rate": _rate(successful, case_count),
        "valid_model_response_rate": _rate(valid_model, case_count),
        "total_predicted_impacts": total_impacts,
        "structurally_valid_citations": claim_valid,
        "unsupported_citations": unsupported,
        "claim_citation_validity": _rate(claim_valid, claim_total),
        "case_citation_validity": _rate(case_cite_valid, case_cite_app),
        "abstention_rate": _rate(abstention, case_count),
        "invalid_model_response_rate": _rate(invalid_model, case_count),
        "retrieval_coverage": retrieval_coverage,
        "avg_latency_ms": (
            round(sum(latencies) / len(latencies), 1) if latencies else None
        ),
        "p95_latency_ms": (
            round(_percentile(latencies, 0.95), 1) if latencies else None
        ),
        "total_tokens": tokens or None,
        "actual_cost_usd": round(cost_sum, 6) if cost_seen else None,
        "outcome_breakdown": outcome_breakdown,
        "numerators": {
            "successful_ai_execution": successful,
            "valid_model_response": valid_model,
            "claim_citation_valid": claim_valid,
            "claim_citation_total": claim_total,
            "case_citation_valid": case_cite_valid,
            "case_citation_applicable": case_cite_app,
            "legitimate_abstention": abstention,
            "invalid_model_response": invalid_model,
            "citation_validation_failure": summary.get("citation_validation_failure"),
            "total_impacts": total_impacts,
        },
        "cases": [
            {
                "case_id": c.get("case_id"),
                "outcome": c.get("outcome"),
                "impact_count": c.get("impact_count"),
                "citations_valid": c.get("citations_valid"),
                "claim_citation_valid": c.get("claim_citation_valid"),
                "claim_citation_total": c.get("claim_citation_total"),
                "citation_error": c.get("citation_error"),
                "latency_ms": c.get("latency_ms"),
            }
            for c in cases
        ],
    }


def build_config_a_phase_comparison(deliverables_dir: Path) -> dict[str, Any]:
    """Load all phase result files under deliverables and build comparison payload."""
    phases: dict[str, Any] = {}
    for key, filename in PHASE_FILES:
        path = deliverables_dir / filename
        payload = _load_json(path)
        metrics = metrics_from_results(payload)
        metrics["label"] = PHASE_LABELS[key]
        metrics["path"] = str(path) if path.is_file() else None
        phases[key] = metrics

    metric_rows = [
        ("Execution success rate", "successful_ai_execution_rate"),
        ("Valid model response rate", "valid_model_response_rate"),
        ("Total predicted impacts", "total_predicted_impacts"),
        ("Structurally valid citations", "structurally_valid_citations"),
        ("Unsupported citations", "unsupported_citations"),
        ("Claim-level citation validity", "claim_citation_validity"),
        ("Case-level citation validity", "case_citation_validity"),
        ("Abstention rate", "abstention_rate"),
        ("Invalid model response rate", "invalid_model_response_rate"),
        ("Retrieval coverage", "retrieval_coverage"),
        ("Average latency (ms)", "avg_latency_ms"),
        ("P95 latency (ms)", "p95_latency_ms"),
        ("Token consumption", "total_tokens"),
        ("Actual cost (USD)", "actual_cost_usd"),
        ("Case count", "case_count"),
        ("Indexed documents", "indexed_documents"),
    ]

    rows = []
    for label, field in metric_rows:
        row = {"metric": label, "values": {}}
        for key, _ in PHASE_FILES:
            row["values"][key] = phases[key].get(field)
        rows.append(row)

    return {
        "title": "Config A exploratory phases",
        "note": (
            "Original predictions are an immutable baseline. Replay re-validates "
            "the same predictions against the fixed citation index. Precision, "
            "Recall, F1 and semantic accuracy are omitted without reviewed ground truth."
        ),
        "phase_order": [k for k, _ in PHASE_FILES],
        "phase_labels": PHASE_LABELS,
        "phases": phases,
        "rows": rows,
    }
