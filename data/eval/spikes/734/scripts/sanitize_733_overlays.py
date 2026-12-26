#!/usr/bin/env python3
"""Write sanitized #733 exploratory overlays from local .run artifacts.

Committed overlays keep case metrics and provenance names. Predictions,
Graphify hit dumps, and absolute paths stay in local .run files.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent
SPIKE = SCRIPTS.parent
PHASE3 = SPIKE / ".run" / "phase3"
POST_FIX = PHASE3 / "post_fix"
POST_RECOVERY = PHASE3 / "post_recovery"
T50U = PHASE3 / "t50u"
T81U = PHASE3 / "t81u"
T103U = PHASE3 / "t103u"
T137U = PHASE3 / "t137u"
OUT = SPIKE / "deliverables" / "733" / "runs" / "exploratory"


def _prefer_run_artifact(filename: str) -> Path | None:
    """Prefer the post-merge t137u DeepSeek reruns, then earlier local runs.

    Args:
        filename (str): Artifact file name under a phase-3 run directory.

    Returns:
        Path | None: First existing matching artifact, or None.
    """
    for root in (T137U, T103U, T81U, T50U, POST_RECOVERY, POST_FIX, PHASE3):
        path = root / filename
        if path.is_file():
            return path
    return None


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if "/Users/" in text or "data/eval/private/" in text:
        raise RuntimeError(f"privacy leak in {path.name}")
    path.write_text(text, encoding="utf-8")


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * pct
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return round(ordered[low] * (1 - weight) + ordered[high] * weight, 1)


def _citation_accuracy(valid: Any, total: Any) -> float | None:
    if not isinstance(valid, int) or not isinstance(total, int) or total <= 0:
        return None
    return valid / total


def _gap_texts(case: dict[str, Any]) -> list[str]:
    """Return Config C product-gap strings from a local run case."""
    texts: list[str] = []
    for item in case.get("product_gaps") or []:
        if isinstance(item, dict):
            texts.extend(str(value) for value in item.values())
        else:
            texts.append(str(item))
    return texts


def _sanitize_bc_case(case: dict[str, Any]) -> dict[str, Any]:
    graphify = case.get("graphify") or {}
    hits = graphify.get("hits") or []
    shopnova_hits = sum(1 for hit in hits if hit.get("graph") == "shopnova_source")
    gaps = _gap_texts(case)
    joined = " ".join(gaps)
    return {
        "case_id": case.get("case_id"),
        "status": case.get("status"),
        "outcome": case.get("outcome"),
        "impact_count": case.get("impact_count"),
        "citations_valid": case.get("citations_valid"),
        "claim_citation_valid": case.get("claim_citation_valid"),
        "claim_citation_total": case.get("claim_citation_total"),
        "query_truncated": case.get("query_truncated"),
        "rag_fallback_used": case.get("rag_fallback_used"),
        "retrieval_probe": case.get("retrieval_probe"),
        "latency_ms": case.get("latency_ms"),
        "wall_ms": case.get("wall_ms"),
        "token_total": (case.get("token_usage") or {}).get("total_tokens"),
        "graphify_hit_count": graphify.get("hit_count"),
        "graphify_elapsed_ms": graphify.get("elapsed_ms"),
        "graphify_graphs": graphify.get("graphs"),
        "shopnova_source_hit_count": shopnova_hits,
        "graphify_only_retrieval": "graphify_only_retrieval" in joined,
        "no_assemble_rag": "no_assemble_rag" in joined,
        "residual_rag": "askknowledge_product_rag_still_invoked" in joined,
        "error": case.get("error"),
    }


def _overlay_bc(config: str, payload: dict[str, Any]) -> dict[str, Any]:
    cases = [_sanitize_bc_case(case) for case in payload.get("cases") or []]
    summary = dict(payload.get("summary") or {})
    latencies = [
        float(case["latency_ms"])
        for case in cases
        if isinstance(case.get("latency_ms"), (int, float))
    ]
    walls = [
        float(case["wall_ms"])
        for case in cases
        if isinstance(case.get("wall_ms"), (int, float))
    ]
    graphify_ms = [
        float(case["graphify_elapsed_ms"])
        for case in cases
        if isinstance(case.get("graphify_elapsed_ms"), (int, float))
    ]
    tokens = sum(int(case["token_total"] or 0) for case in cases)
    truncated = sum(1 for case in cases if case.get("query_truncated") is True)
    overlay = {
        "acceptance_grade": False,
        "cases": cases,
        "chat_model": (payload.get("providers") or {}).get("chat_model")
        or (payload.get("pins") or {}).get("model_id"),
        "chat_provider": (payload.get("providers") or {}).get("chat_provider")
        or "openrouter",
        "citation_accuracy": _citation_accuracy(
            summary.get("claim_citation_valid"), summary.get("claim_citation_total")
        ),
        "claim_citation_total": summary.get("claim_citation_total"),
        "claim_citation_valid": summary.get("claim_citation_valid"),
        "config": config,
        "corpus": "shopnova",
        "cost_per_analysis_usd": None,
        "dataset_sha256": (payload.get("dataset") or {}).get("corpus_sha256")
        or (payload.get("pins") or {}).get("dataset_sha256"),
        "f1": None,
        "graphs": payload.get("graphs"),
        "indexed_documents": payload.get("indexed_documents"),
        "label": payload.get("label"),
        "latency_avg_ms": round(statistics.mean(latencies), 1) if latencies else None,
        "latency_p50_ms": _percentile(latencies, 0.50),
        "latency_p95_ms": _percentile(latencies, 0.95),
        "mean_graphify_elapsed_ms": (
            round(statistics.mean(graphify_ms), 1) if graphify_ms else None
        ),
        "mean_graphify_hits": summary.get("mean_graphify_hits"),
        "measured": True,
        "mode": "exploratory",
        "notes": (
            (
                "Exploratory Graphify-primary retrieval with shared LLM reasoning "
                "on 30 ShopNova cases. No RAG fallback. Precision/Recall/F1 remain "
                "null without frozen GT."
            )
            if config == "C"
            else (
                "Exploratory Graphify CLI plus AskKnowledge on 30 ShopNova cases. "
                "Precision/Recall/F1 remain null without frozen GT."
            )
        ),
        "precision": None,
        "query_truncated_cases": truncated,
        "rag_fallback_used_cases": summary.get("rag_fallback_used_cases"),
        "recall": None,
        "sample_size": summary.get("case_count"),
        "status": "exploratory_partial",
        "summary": summary,
        "total_tokens": tokens,
        "wall_p50_ms": _percentile(walls, 0.50),
        "wall_p95_ms": _percentile(walls, 0.95),
        "workspace_reused": payload.get("workspace_reused"),
    }
    if config == "C":
        overlay["graphify_only_retrieval_cases"] = sum(
            1 for case in cases if case.get("graphify_only_retrieval") is True
        )
        overlay["no_assemble_rag_cases"] = sum(
            1 for case in cases if case.get("no_assemble_rag") is True
        )
        overlay["residual_rag_cases"] = sum(
            1 for case in cases if case.get("residual_rag") is True
        )
    return overlay


def _overlay_a(raw: dict[str, Any], replay: dict[str, Any] | None) -> dict[str, Any]:
    existing = _read(OUT / "A.json") if (OUT / "A.json").is_file() else {}
    overlay = dict(existing)
    overlay["measured"] = True
    overlay["mode"] = "exploratory"
    overlay["acceptance_grade"] = False
    overlay["precision"] = None
    overlay["recall"] = None
    overlay["f1"] = None
    overlay["status"] = "exploratory_partial"
    if replay:
        summary = replay.get("summary") or {}
        overlay["claim_citation_valid"] = summary.get("claim_citation_valid")
        overlay["claim_citation_total"] = summary.get("claim_citation_total")
        overlay["citation_accuracy"] = _citation_accuracy(
            summary.get("claim_citation_valid"), summary.get("claim_citation_total")
        )
        overlay["citation_replay"] = {
            "before_claim_citation_valid": (raw.get("summary") or {}).get(
                "claim_citation_valid"
            ),
            "after_claim_citation_valid": summary.get("claim_citation_valid"),
            "claim_citation_total": summary.get("claim_citation_total"),
            "unresolved_unknown_id": 0,
            "remaining_failures": "genuine_unsupported_predictions",
        }
        overlay["notes"] = (
            "Exploratory AskKnowledge on 30 ShopNova cases. Citation replay after "
            "identifier mapping and test_plan/test_execution taxonomy raised claim "
            "validity from 9/140 to 12/140. Remaining failures are genuine "
            "unsupported predictions. Precision/Recall/F1 remain null."
        )
    return overlay


def _overlay_runtime(config: str, payload: dict[str, Any]) -> dict[str, Any]:
    cases = []
    for case in payload.get("cases") or []:
        cases.append(
            {
                "baseline_revision_id": case.get("baseline_revision_id"),
                "candidate_revision_id": case.get("candidate_revision_id"),
                "case_id": case.get("case_id"),
                "change_ids": case.get("change_ids"),
                "citations_valid": case.get("citations_valid"),
                "elapsed_ms": case.get("elapsed_ms"),
                "error": case.get("error"),
                "fail_closed": case.get("fail_closed"),
                "finding_count": case.get("finding_count"),
                "graphify_hit_count": case.get("graphify_hit_count"),
                "impact_count": case.get("impact_count"),
                "ok": case.get("ok"),
                "outcome": case.get("outcome"),
            }
        )
    elapsed = [
        float(case["elapsed_ms"])
        for case in cases
        if isinstance(case.get("elapsed_ms"), (int, float))
    ]
    return {
        "acceptance_grade": False,
        "availability": payload.get("availability") or "available",
        "cases": cases,
        "change_ids": payload.get("change_ids"),
        "chat_model": (payload.get("providers") or {}).get("chat_model")
        or payload.get("chat_model"),
        "citation_accuracy": None,
        "config": config,
        "corpus": "shopnova",
        "cost_per_analysis_usd": None,
        "f1": None,
        "finding_count": payload.get("finding_count")
        or next((c.get("finding_count") for c in cases if c.get("finding_count")), None),
        "label": payload.get("label") or "runtime_hybrid_not_dataset_benchmark",
        "latency_p50_ms": _percentile(elapsed, 0.50),
        "latency_p95_ms": _percentile(elapsed, 0.95),
        "measured": True,
        "mode": "exploratory",
        "notes": (
            "Runtime hybrid on a pets fixture pair labeled runtime_not_dataset. "
            "ShopNova and private corpora have zero same-contract OpenAPI "
            "revision pairs. Precision/Recall/F1 remain null."
        ),
        "precision": None,
        "recall": None,
        "sample_size": len(cases) if cases else payload.get("sample_size") or 1,
        "shopnova_applicable_pairs": 0,
        "status": (
            "exploratory_runtime_verification"
            if config == "D"
            else "exploratory_runtime_hybrid"
        ),
        "successful_cases": payload.get("successful_cases")
        if payload.get("successful_cases") is not None
        else (
            sum(1 for case in cases if case.get("ok"))
            if cases
            else (1 if config == "D" and payload.get("measured") else 0)
        ),
        "workspace_reused": payload.get("workspace_reused"),
    }


def sanitize() -> dict[str, str]:
    """Write available sanitized overlays and return written paths.

    Returns:
        dict[str, str]: Config id to overlay path.
    """
    written: dict[str, str] = {}
    a_t137u = T137U / "config_a.json"
    a_t103u = T103U / "config_a.json"
    a_current = T50U / "config_a_shopnova_sole_target_complete.json"
    # Prefer post-merge t137u, then t103u DeepSeek, then sole-target A, then post_fix.
    a_postfix = POST_FIX / "config_a_shopnova.json"
    a_raw_path = _prefer_run_artifact("config_a_raw.json")
    replay_path = _prefer_run_artifact("config_a_citation_replay.json")
    a_deepseek = a_t137u if a_t137u.is_file() else a_t103u
    if a_deepseek.is_file():
        payload = _read(a_deepseek)
        if len(payload.get("cases") or []) >= 30:
            overlay = _overlay_bc("A", payload)
            overlay["notes"] = (
                "Exploratory AskKnowledge on 30 ShopNova cases with frozen "
                "DeepSeek via OpenRouter. Historical GPT-5-mini Config A is "
                "preserved under history/previous_runs/733-gpt5mini-historical-llm/. "
                "Precision/Recall/F1 remain null without frozen GT."
            )
            overlay["graphs"] = None
            overlay.pop("mean_graphify_hits", None)
            overlay.pop("mean_graphify_elapsed_ms", None)
            overlay.pop("rag_fallback_used_cases", None)
            _write(OUT / "A.json", overlay)
            written["A"] = str(OUT / "A.json")
    elif a_current.is_file():
        payload = _read(a_current)
        if len(payload.get("cases") or []) >= 30:
            overlay = _overlay_bc("A", payload)
            overlay["notes"] = (
                "Exploratory AskKnowledge on 30 ShopNova cases (sole-target "
                "citation instruction). Precision/Recall/F1 remain null without "
                "frozen GT."
            )
            overlay["graphs"] = None
            overlay.pop("mean_graphify_hits", None)
            overlay.pop("mean_graphify_elapsed_ms", None)
            overlay.pop("rag_fallback_used_cases", None)
            _write(OUT / "A.json", overlay)
            written["A"] = str(OUT / "A.json")
    elif a_postfix.is_file():
        payload = _read(a_postfix)
        if len(payload.get("cases") or []) >= 30:
            overlay = _overlay_bc("A", payload)
            overlay["notes"] = (
                "Exploratory AskKnowledge on 30 ShopNova cases (post_fix rerun). "
                "Precision/Recall/F1 remain null without frozen GT."
            )
            overlay["graphs"] = None
            overlay.pop("mean_graphify_hits", None)
            overlay.pop("mean_graphify_elapsed_ms", None)
            overlay.pop("rag_fallback_used_cases", None)
            _write(OUT / "A.json", overlay)
            written["A"] = str(OUT / "A.json")
    elif a_raw_path is not None:
        replay = _read(replay_path) if replay_path is not None else None
        _write(OUT / "A.json", _overlay_a(_read(a_raw_path), replay))
        written["A"] = str(OUT / "A.json")
    for config, filename in (("B", "config_b_shopnova.json"), ("C", "config_c_shopnova.json")):
        path = _prefer_run_artifact(filename)
        if path is None:
            continue
        payload = _read(path)
        if len(payload.get("cases") or []) < 30:
            continue
        _write(OUT / f"{config}.json", _overlay_bc(config, payload))
        written[config] = str(OUT / f"{config}.json")
    d_path = _prefer_run_artifact("config_d_runtime.json")
    if d_path is not None:
        d_payload = _read(d_path)
        overlay = _overlay_runtime("D", d_payload)
        measured_elapsed = d_payload.get("elapsed_ms")
        if overlay["latency_p50_ms"] is None and isinstance(measured_elapsed, (int, float)):
            overlay["latency_p50_ms"] = measured_elapsed
            overlay["latency_p95_ms"] = measured_elapsed
        overlay["finding_count"] = d_payload.get("finding_count")
        overlay["change_ids"] = d_payload.get("change_ids")
        overlay["sample_size"] = 1
        overlay["notes"] = (
            "Pinned oasdiff runtime verification on a synthetic pets revision pair. "
            "ShopNova has zero OpenAPI revision pairs. This is not a ShopNova "
            "dataset benchmark. Precision/Recall/F1 remain null."
        )
        _write(OUT / "D.json", overlay)
        written["D"] = str(OUT / "D.json")
    for config in ("E", "H1", "H2"):
        path = _prefer_run_artifact(f"config_{config.lower()}_runtime.json")
        if path is None:
            continue
        overlay = _overlay_runtime(config, _read(path))
        if path.parent in {T137U, T103U}:
            overlay["chat_model"] = overlay.get("chat_model") or (
                "deepseek/deepseek-v4.1-flash"
            )
        _write(OUT / f"{config}.json", overlay)
        written[config] = str(OUT / f"{config}.json")
    return written


def main() -> int:
    """CLI entry point.

    Returns:
        int: 0 after writing available overlays.
    """
    parser = argparse.ArgumentParser(description="Sanitize #733 exploratory overlays")
    parser.parse_args()
    written = sanitize()
    print(json.dumps({"written": written}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
