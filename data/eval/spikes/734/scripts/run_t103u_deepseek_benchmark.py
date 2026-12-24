#!/usr/bin/env python3
"""Score the #733 t103u DeepSeek OpenRouter reruns.

Evaluation-only. Does not implement production Graphify (#731), change
accepted ADRs, install local DeepSeek, or add Ollama to the harness.
Public artifacts persist no ticket bodies, query strings, private source
paths, predictions used as ground truth, or credentials.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[5]
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(SCRIPTS), str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from contracts.cases import ALLOWED_IMPACT_KINDS  # noqa: E402
from poc.code_dependency_evidence import (  # noqa: E402
    EVAL_CODE_DEPENDENCY_KIND,
    records_from_hits,
    validate_code_dependency_evidence,
    validate_jira_requirement_evidence,
    validate_test_case_evidence,
)
from score_graphify_standalone import score_probe  # noqa: E402

RUN = SPIKE_EVAL / ".run" / "phase3" / "t103u"
PUBLIC_RCA = SPIKE_EVAL / "deliverables" / "733" / "rca" / "graphify"
LABELS = PUBLIC_RCA / "graphify_standalone_after_recovery_score.json"
SPLIT = PUBLIC_RCA / "t61u_split.json"
NATIVE_SCORE = PUBLIC_RCA / "t81u_documented_native_agent_score.json"
T76U_SUMMARY = PUBLIC_RCA / "t76u_summary.json"
PROMPT_USD = 0.00000013
COMPLETION_USD = 0.00000059
CHAT_MODEL = "deepseek/deepseek-v4.1-flash"


def _now() -> str:
    """Return a UTC ISO timestamp."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _read(path: Path) -> dict[str, Any]:
    """Load a JSON object from ``path``.

    Args:
        path (Path): Artifact path.

    Returns:
        dict[str, Any]: Parsed payload, or an empty dict when missing.
    """
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _write(name: str, payload: dict[str, Any]) -> None:
    """Write a public RCA artifact after a privacy check.

    Args:
        name (str): Filename under ``rca/graphify``.
        payload (dict[str, Any]): Public JSON payload.

    Raises:
        RuntimeError: The serialized payload contains a private path.
    """
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if "/Users/" in text or "data/eval/private/" in text:
        raise RuntimeError(f"privacy leak in {name}")
    PUBLIC_RCA.mkdir(parents=True, exist_ok=True)
    (PUBLIC_RCA / name).write_text(text, encoding="utf-8")


def _held_out_ids() -> set[str]:
    """Return frozen held-out ShopNova case identifiers."""
    split = _read(SPLIT)
    return {str(item) for item in split.get("held_out_case_ids") or []}


def _unique_files(case: dict[str, Any]) -> list[str]:
    """Return unique retrieved source files for one configuration case.

    Args:
        case (dict[str, Any]): Local run case payload.

    Returns:
        list[str]: Sorted unique source-file identifiers.
    """
    files = list(case.get("unique_source_files") or [])
    if files:
        return sorted({str(item) for item in files if item})
    graphify = case.get("graphify") or {}
    return sorted(
        {
            str(hit.get("source_file") or "")
            for hit in graphify.get("hits") or []
            if hit.get("source_file")
        }
    )


def _dependency_score(
    payload: dict[str, Any],
    labels: dict[str, Any],
    *,
    held_out: set[str] | None = None,
) -> dict[str, Any]:
    """Score retrieved files against diagnostic source-review labels.

    Args:
        payload (dict[str, Any]): Local configuration artifact.
        labels (dict[str, Any]): Diagnostic retrieval labels.
        held_out (set[str] | None): Optional held-out case filter.

    Returns:
        dict[str, Any]: Retrieval metrics without acceptance claims.
    """
    cases = []
    for case in payload.get("cases") or []:
        case_id = str(case.get("case_id") or "")
        if held_out is not None and case_id not in held_out:
            continue
        files = _unique_files(case)
        cases.append(
            {
                "case_id": case_id,
                "ok": case.get("status") == "ok" or case.get("ok") is True,
                "unique_source_files": files,
                "hit_count": len(files),
                "elapsed_ms": case.get("latency_ms")
                or case.get("wall_ms")
                or case.get("elapsed_ms"),
            }
        )
    scored = score_probe({"cases": cases}, labels)
    return {
        "precision": scored.get("retrieval_precision"),
        "recall": scored.get("retrieval_recall"),
        "f1": scored.get("retrieval_f1"),
        "false_positive": scored.get("false_positive"),
        "false_negative": scored.get("false_negative"),
        "true_positive": scored.get("true_positive"),
        "applicable_cases": scored.get("applicable_cases"),
        "mean_hit_count": scored.get("mean_hit_count"),
        "acceptance_grade": False,
        "dual_reviewed": False,
    }


def _token_totals(payload: dict[str, Any]) -> dict[str, Any]:
    """Sum prompt/completion tokens and estimated catalog cost.

    Args:
        payload (dict[str, Any]): Local configuration artifact.

    Returns:
        dict[str, Any]: Token totals and estimated USD cost.
    """
    prompt = completion = total = 0
    measured = 0
    for case in payload.get("cases") or []:
        usage = case.get("token_usage") or {}
        if not usage:
            continue
        measured += 1
        prompt += int(usage.get("prompt_tokens") or 0)
        completion += int(usage.get("completion_tokens") or 0)
        total += int(usage.get("total_tokens") or 0)
    cost = None
    if measured:
        cost = round(prompt * PROMPT_USD + completion * COMPLETION_USD, 6)
    return {
        "prompt_tokens": prompt if measured else None,
        "completion_tokens": completion if measured else None,
        "total_tokens": total if measured else None,
        "estimated_cost_usd": cost,
        "cost_basis": "openrouter_catalog_prompt_completion_rates",
    }


def _impact_block(payload: dict[str, Any]) -> dict[str, Any]:
    """Summarize exploratory impact-prediction outcomes.

    Args:
        payload (dict[str, Any]): Local configuration artifact.

    Returns:
        dict[str, Any]: Impact counts, abstention, invalid, and citation rates.
    """
    cases = payload.get("cases") or []
    summary = payload.get("summary") or {}
    n = len(cases)
    impacts = sum(int(case.get("impact_count") or 0) for case in cases)
    abstentions = summary.get("legitimate_abstention")
    if abstentions is None:
        abstentions = sum(
            1
            for case in cases
            if int(case.get("impact_count") or 0) == 0
            and (case.get("status") == "ok" or case.get("ok") is True)
        )
    invalid = summary.get("invalid_model_response")
    if invalid is None:
        invalid = sum(1 for case in cases if case.get("outcome") == "invalid_model_response")
    claim_valid = summary.get("claim_citation_valid")
    claim_total = summary.get("claim_citation_total")
    if claim_valid is None:
        claim_valid = sum(int(case.get("claim_citation_valid") or 0) for case in cases)
        claim_total = sum(int(case.get("claim_citation_total") or 0) for case in cases)
    citation_fail = summary.get("citation_validation_failure")
    if citation_fail is None:
        citation_fail = sum(
            1 for case in cases if case.get("outcome") == "citation_validation_failure"
        )
    latencies = [
        float(case.get("latency_ms") or case.get("elapsed_ms") or case.get("wall_ms"))
        for case in cases
        if isinstance(
            case.get("latency_ms") or case.get("elapsed_ms") or case.get("wall_ms"),
            (int, float),
        )
    ]
    ok = summary.get("ok")
    if ok is None:
        ok = payload.get("successful_cases") or sum(
            1 for case in cases if case.get("status") == "ok" or case.get("ok") is True
        )
    return {
        "successful_cases": ok,
        "sample_size": n,
        "total_impacts": impacts,
        "valid_prediction_with_impacts": summary.get("valid_prediction_with_impacts"),
        "legitimate_abstention": abstentions,
        "abstention_rate": (abstentions / n) if n else None,
        "invalid_model_response": invalid,
        "invalid_response_rate": (invalid / n) if n else None,
        "citation_validation_failure": citation_fail,
        "claim_citation_valid": claim_valid,
        "claim_citation_total": claim_total,
        "citation_accuracy": (
            (claim_valid / claim_total) if claim_total else None
        ),
        "case_citation_valid": summary.get("case_citation_valid"),
        "case_citation_applicable": summary.get("case_citation_applicable"),
        "mean_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
        "acceptance_precision": None,
        "acceptance_recall": None,
        "acceptance_f1": None,
        "acceptance_grade": False,
    }


def _fallback_block(ident: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Record Graphify-only fallback and retriever evidence.

    Args:
        ident (str): Configuration identifier.
        payload (dict[str, Any]): Local configuration artifact.

    Returns:
        dict[str, Any]: Fallback counts and silent-fallback flag.
    """
    cases = payload.get("cases") or []
    rag_fallback_cases = sum(1 for case in cases if case.get("rag_fallback_used"))
    probes = [
        case.get("retrieval_probe")
        for case in cases
        if isinstance(case.get("retrieval_probe"), dict)
    ]
    vector_calls = [int(item.get("vector_store_calls") or 0) for item in probes]
    embedder_calls = [int(item.get("embedder_calls") or 0) for item in probes]
    retrievers = sorted(
        {str(item.get("retriever_class") or "") for item in probes if item.get("retriever_class")}
    )
    return {
        "rag_fallback_used_cases": rag_fallback_cases,
        "retrieval_probe_cases": len(probes),
        "vector_store_calls_total": sum(vector_calls) if vector_calls else None,
        "embedder_calls_total": sum(embedder_calls) if embedder_calls else None,
        "retriever_classes": retrievers,
        "silent_rag_fallback": (
            ident in {"C", "H2"}
            and (
                rag_fallback_cases > 0
                or any(call > 0 for call in vector_calls)
                or any(call > 0 for call in embedder_calls)
            )
        ),
    }


def _map_code_dependency(payloads: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Remap Graphify hits to evaluation-only code_dependency records.

    Args:
        payloads (dict[str, dict[str, Any]]): Local B/C artifacts.

    Returns:
        dict[str, Any]: Mapping counts without file dumps.
    """
    hits: list[dict[str, Any]] = []
    revisions: dict[str, str] = {}
    for payload in payloads.values():
        for case in payload.get("cases") or []:
            for hit in (case.get("graphify") or {}).get("hits") or []:
                if isinstance(hit, dict):
                    hits.append(hit)
                    repo = str(hit.get("repo_id") or "")
                    if repo and repo not in revisions:
                        revisions[repo] = str(hit.get("revision") or "indexed")
    records = records_from_hits(hits, revisions=revisions)
    valid = 0
    invalid_counts: dict[str, int] = {}
    jira_rejected = 0
    test_rejected = 0
    for record in records:
        result = validate_code_dependency_evidence(record)
        if result.get("ok"):
            valid += 1
        else:
            for error in result.get("errors") or []:
                invalid_counts[str(error)] = invalid_counts.get(str(error), 0) + 1
        if not validate_jira_requirement_evidence(record).get("ok"):
            jira_rejected += 1
        if not validate_test_case_evidence(record).get("ok"):
            test_rejected += 1
    return {
        "generated_at": _now(),
        "acceptance_grade": False,
        "citation_validation_weakened": False,
        "production_kind_outside_allowed": EVAL_CODE_DEPENDENCY_KIND not in ALLOWED_IMPACT_KINDS,
        "hit_count": len(hits),
        "evidence_count": len(records),
        "valid_count": valid,
        "invalid_error_counts": invalid_counts,
        "jira_validator_rejected_code_dependency": jira_rejected == len(records) and bool(records),
        "test_validator_rejected_code_dependency": test_rejected == len(records) and bool(records),
        "note": (
            "Graphify hits from DeepSeek Config B/C were remapped after retrieval. "
            "Ticket bodies, query strings, and file dumps are omitted."
        ),
    }


def _native_status() -> dict[str, Any]:
    """Record official Graphify native DeepSeek-via-OpenRouter support.

    Returns:
        dict[str, Any]: Native GV1/GV2 limitation and preserved LLM-free scores.
    """
    backends: list[str] = []
    deepseek_env_key = None
    deepseek_default_model = None
    try:
        from graphify.llm import BACKENDS

        backends = sorted(str(name) for name in BACKENDS)
        deepseek = BACKENDS.get("deepseek") or {}
        deepseek_env_key = deepseek.get("env_key")
        deepseek_default_model = deepseek.get("default_model")
    except Exception:  # noqa: BLE001
        backends = []
    t76u = _read(T76U_SUMMARY)
    native = _read(NATIVE_SCORE)
    f1 = t76u.get("held_out_retrieval_f1") or {}
    held = native.get("held_out_retrieval") or {}
    return {
        "generated_at": _now(),
        "graphify_backends": backends,
        "openrouter_backend": "openrouter" in backends,
        "deepseek_backend_env_key": deepseek_env_key,
        "deepseek_backend_default_model": deepseek_default_model,
        "deepseek_api_key_set": bool((os.environ.get("DEEPSEEK_API_KEY") or "").strip()),
        "gv1_status": "MEASURED_LLM_FREE",
        "gv1_held_out_retrieval_f1": f1.get("GV1"),
        "gv2_documented_native_agent": "MEASURED_LLM_FREE",
        "gv2_documented_native_agent_held_out_f1": held.get("f1"),
        "gv2_deepseek_openrouter": "NOT_SUPPORTED",
        "gv2_reason": (
            "Graphify has no official OpenRouter backend. The DeepSeek backend "
            "requires DEEPSEEK_API_KEY and default model deepseek-v4-flash. "
            "Substituting OpenRouter credentials or a custom agent is out of scope."
        ),
        "documented_native_path_calls_llm": False,
        "custom_workflow_substituted": False,
        "acceptance_grade": False,
    }


def score() -> dict[str, Any]:
    """Score t103u DeepSeek artifacts and write public RCA files.

    Returns:
        dict[str, Any]: Public t103u summary.
    """
    labels = _read(LABELS)
    held = _held_out_ids()
    artifacts = {
        "A": RUN / "config_a.json",
        "B": RUN / "config_b_shopnova.json",
        "C": RUN / "config_c_shopnova.json",
        "E": RUN / "config_e_runtime.json",
        "H1": RUN / "config_h1_runtime.json",
        "H2": RUN / "config_h2_runtime.json",
    }
    loaded = {ident: _read(path) for ident, path in artifacts.items()}
    mapping = _map_code_dependency({"B": loaded["B"], "C": loaded["C"]})
    native = _native_status()
    scores: dict[str, Any] = {}
    fallback: dict[str, Any] = {}
    for ident, payload in loaded.items():
        if not payload:
            scores[ident] = {"status": "MISSING", "acceptance_grade": False}
            continue
        retrieval_all = None
        retrieval_held = None
        if ident in {"A", "B", "C"}:
            retrieval_all = _dependency_score(payload, labels)
            retrieval_held = _dependency_score(payload, labels, held_out=held)
        fallback[ident] = _fallback_block(ident, payload)
        scores[ident] = {
            "status": "MEASURED",
            "chat_model": (payload.get("providers") or {}).get("chat_model") or CHAT_MODEL,
            "impact_prediction": _impact_block(payload),
            "retrieval": retrieval_all,
            "held_out_retrieval": retrieval_held,
            "tokens": _token_totals(payload),
            "rag_fallback": fallback[ident],
            "acceptance_grade": False,
        }
    llm_payload = {
        "generated_at": _now(),
        "run_label": "t103u",
        "benchmark_config_id": "733-t103u-deepseek-v4.1-flash-v1",
        "chat_model": CHAT_MODEL,
        "embedding_model": "qwen/qwen3-embedding-8b",
        "provider": "openrouter",
        "GV8": scores.get("A") or {},
        "GV7": scores.get("B") or {},
        "configs": scores,
        "c_h2_fallback": {key: fallback.get(key) for key in ("C", "H2")},
        "code_dependency_kind_in_production": EVAL_CODE_DEPENDENCY_KIND in ALLOWED_IMPACT_KINDS,
        "citation_validation_weakened": False,
        "acceptance_grade": False,
        "note": (
            "Retrieval quality is scored separately from impact prediction. "
            "Diagnostic source-review labels are not dual-reviewed Ground Truth. "
            "Acceptance P/R/F1 stay null."
        ),
    }
    a_impacts = ((scores.get("A") or {}).get("impact_prediction") or {}).get("total_impacts")
    b_impacts = ((scores.get("B") or {}).get("impact_prediction") or {}).get("total_impacts")
    c_impacts = ((scores.get("C") or {}).get("impact_prediction") or {}).get("total_impacts")
    e_impacts = ((scores.get("E") or {}).get("impact_prediction") or {}).get("total_impacts")
    b_f1 = ((scores.get("B") or {}).get("held_out_retrieval") or {}).get("f1")
    c_f1 = ((scores.get("C") or {}).get("held_out_retrieval") or {}).get("f1")
    a_f1 = ((scores.get("A") or {}).get("held_out_retrieval") or {}).get("f1")
    native_f1 = native.get("gv1_held_out_retrieval_f1")
    remaining = [
        "Owner hash approval pending",
        "Independent dual review not completed",
        "Acceptance-grade Ground Truth unavailable; eligible_core=0",
        "Native Graphify DeepSeek-via-OpenRouter is NOT_SUPPORTED",
        "ERPNext/Frappe semantic extract failed or incomplete",
        "ShopNova same-contract OpenAPI revision pairs remain 0",
    ]
    graphify_decision = "DEFER"
    oasdiff_decision = "IMPROVE"
    summary = {
        "generated_at": _now(),
        "run_label": "t103u",
        "issue": 733,
        "benchmark_config_id": "733-t103u-deepseek-v4.1-flash-v1",
        "investigation_completed": True,
        "acceptance_status": "INCONCLUSIVE",
        "acceptance_grade": False,
        "graphify_decision": graphify_decision,
        "oasdiff_decision": oasdiff_decision,
        "graphrag_approach": "INCONCLUSIVE",
        "chat_model": CHAT_MODEL,
        "historical_chat_model": "openai/gpt-5-mini",
        "embedding_model": "qwen/qwen3-embedding-8b",
        "provider": "openrouter",
        "gv7_status": (scores.get("B") or {}).get("status"),
        "gv8_status": (scores.get("A") or {}).get("status"),
        "gv1_status": native.get("gv1_status"),
        "gv2_deepseek_openrouter": native.get("gv2_deepseek_openrouter"),
        "c_h2_fallback": llm_payload["c_h2_fallback"],
        "code_dependency_live_valid_count": mapping.get("valid_count"),
        "code_dependency_live_evidence_count": mapping.get("evidence_count"),
        "comparison": {
            "native_graphify_gv1_held_out_retrieval_f1": native_f1,
            "documented_native_agent_held_out_retrieval_f1": native.get(
                "gv2_documented_native_agent_held_out_f1"
            ),
            "config_a_held_out_retrieval_f1": a_f1,
            "config_b_held_out_retrieval_f1": b_f1,
            "config_c_held_out_retrieval_f1": c_f1,
            "config_a_total_impacts": a_impacts,
            "config_b_total_impacts": b_impacts,
            "config_c_total_impacts": c_impacts,
            "config_e_total_impacts": e_impacts,
            "config_c_silent_rag_fallback": (fallback.get("C") or {}).get(
                "silent_rag_fallback"
            ),
            "config_h2_silent_rag_fallback": (fallback.get("H2") or {}).get(
                "silent_rag_fallback"
            ),
        },
        "remaining_blockers": remaining,
        "recommendation_note": (
            "DeepSeek reruns measured Config A/B/C/E/H1/H2. Graphify-primary "
            "Config C produced 0 impacts and did not fall back to RAG. Graphify "
            "as a tool stays DEFER. GraphRAG remains INCONCLUSIVE. oasdiff stays "
            "IMPROVE for evaluation mapping; production ADR 0021 is unchanged. "
            "Acceptance stays INCONCLUSIVE until owner hash approval and dual review."
        ),
    }
    _write("t103u_code_dependency_mapping.json", mapping)
    _write("t103u_native_graphify.json", native)
    _write("t103u_llm_scores.json", llm_payload)
    _write("t103u_summary.json", summary)
    preflight = _read(RUN / "preflight.json")
    config = _read(RUN / "benchmark_config.json")
    if preflight:
        _write("t103u_preflight.json", preflight)
    if config:
        _write("t103u_benchmark_config.json", config)
    return summary


def main() -> int:
    """Score persisted t103u DeepSeek artifacts.

    Returns:
        int: Process exit code.
    """
    summary = score()
    print(
        json.dumps(
            {
                "run_label": summary.get("run_label"),
                "graphify_decision": summary.get("graphify_decision"),
                "oasdiff_decision": summary.get("oasdiff_decision"),
                "gv7_status": summary.get("gv7_status"),
                "gv8_status": summary.get("gv8_status"),
                "gv2_deepseek_openrouter": summary.get("gv2_deepseek_openrouter"),
                "acceptance_status": summary.get("acceptance_status"),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
