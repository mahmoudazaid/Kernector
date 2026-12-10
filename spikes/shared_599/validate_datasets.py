"""Validate ``data/eval/spikes/599`` fixtures (deterministic + structure).

Separates smoke/repro checks from live LLM evaluation. Does **not** treat
``reference_answer`` copies, synthetic Test Design drafts, or ``approved``
flags as proof of LLM correctness.

Usage (repo root)::

    export LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
    uv run python -m spikes.shared_599.validate_datasets

Writes ``docs/spikes/599-evaluation-platform/evidence/dataset_validation_*.json``.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from application.contracts import RetrieveRequest
from application.turn_routing import (
    WorkflowReadiness,
    WorkflowSignalResult,
    classify_turn,
)
from composition.container import load_runtime_settings
from composition.evaluate import build_evaluate_knowledge

ROOT = Path(__file__).resolve().parents[2]
SPIKE = ROOT / "data" / "eval" / "spikes" / "599"
EVIDENCE_DIR = ROOT / "docs" / "spikes" / "599-evaluation-platform" / "evidence"


def _disable_vendor_tracing() -> None:
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"


def _signals_for(key: str):
    def ready(hint: str):
        result = WorkflowSignalResult(
            workflow_hint=hint,
            readiness=WorkflowReadiness.READY,
            reason="workflow_ready",
        )
        return lambda request: result

    def incomplete(
        hint: str,
        reason: str = "incomplete_workflow",
        missing: tuple[str, ...] = ("selected_titles",),
    ):
        result = WorkflowSignalResult(
            workflow_hint=hint,
            readiness=WorkflowReadiness.INCOMPLETE,
            reason=reason,
            missing_fields=missing,
            clarification_context={
                "workflow_hint": hint,
                "missing_fields": missing,
            },
        )
        return lambda request: result

    if key == "none":
        return ()
    if key == "ready_drive":
        return (ready("drive_export"),)
    if key == "incomplete_drive":
        return (incomplete("drive_export"),)
    if key == "ready_td_incomplete_drive":
        return (ready("test_design"), incomplete("drive_export"))
    if key == "unavailable_drive":
        result = WorkflowSignalResult(
            workflow_hint="drive_export",
            readiness=WorkflowReadiness.INCOMPLETE,
            reason="tool_unavailable",
            missing_fields=(),
        )
        return (lambda request: result,)
    raise ValueError(f"unknown signals key: {key}")


def validate() -> dict[str, Any]:
    """Run structure, BM25 repro, corpus grounding, and routing checks."""
    cases = json.loads((ROOT / "data" / "eval" / "cases.json").read_text())[
        "cases"
    ]
    docs = json.loads((ROOT / "data" / "eval" / "corpus.json").read_text())
    gold_rag = json.loads((SPIKE / "gold_rag.json").read_text())
    gold_r = json.loads((SPIKE / "gold_routing.json").read_text())
    gold_td = json.loads((SPIKE / "gold_test_design.json").read_text())
    routing = json.loads((SPIKE / "routing_cases.json").read_text())
    wa = json.loads((SPIKE / "outputs" / "workload_a.json").read_text())
    wb = json.loads((SPIKE / "outputs" / "workload_b.json").read_text())
    td_ev = json.loads((SPIKE / "test_design_evidence.json").read_text())
    cmap = json.loads((SPIKE / "rag_case_map.json").read_text())
    findings: list[dict[str, Any]] = []

    ask_ids = [c["id"] for c in cases if c.get("kind") == "ask"]
    findings.append(
        {
            "sev": "ok" if ask_ids == cmap["ask_case_ids"] else "error",
            "id": "rag_case_map",
            "detail": {"map": cmap["ask_case_ids"], "cases": ask_ids},
        }
    )
    wa_ids = [o["case_id"] for o in wa["observations"]]
    findings.append(
        {
            "sev": "ok" if wa_ids == ask_ids else "error",
            "id": "workload_a_ids",
            "detail": {"obs": wa_ids, "cases": ask_ids},
        }
    )
    gold_ids = [c["case_id"] for c in gold_rag["cases"]]
    findings.append(
        {
            "sev": "ok" if gold_ids == ask_ids else "error",
            "id": "gold_rag_ids",
            "detail": {"gold": gold_ids, "cases": ask_ids},
        }
    )

    for obs in wa["observations"]:
        circular = (
            obs.get("answer_source") == "reference_answer"
            and obs.get("answer") == obs.get("reference_answer")
        )
        findings.append(
            {
                "sev": "critical" if circular else "ok",
                "id": f"answer_independence:{obs['case_id']}",
                "detail": {
                    "answer_source": obs.get("answer_source"),
                    "retrieval": obs.get("retrieval"),
                    "mode": wa.get("mode"),
                },
            }
        )

    if gold_rag.get("status") in {"approved", "human-approved"}:
        findings.append(
            {
                "sev": "critical",
                "id": "gold_rag_status",
                "detail": (
                    f"status={gold_rag.get('status')}; offline reference "
                    "copies cannot prove LLM answer/Judge correctness"
                ),
            }
        )

    corp_ids = {d["source_id"] for d in docs}
    findings.append(
        {
            "sev": "ok",
            "id": "corpus_count",
            "detail": {"n_docs": len(corp_ids), "ids": sorted(corp_ids)},
        }
    )

    for case in cases:
        if case.get("kind") != "ask":
            continue
        for sid in case.get("expected_source_ids") or []:
            if sid not in corp_ids:
                findings.append(
                    {
                        "sev": "error",
                        "id": f"missing_corpus:{case['id']}:{sid}",
                    }
                )
        obs = next(o for o in wa["observations"] if o["case_id"] == case["id"])
        retrieved_ids = {h["source_id"] for h in obs["retrieved_contexts"]}
        expected = set(case.get("expected_source_ids") or [])
        if case.get("expected_answer_mode") == "insufficient":
            findings.append(
                {
                    "sev": "ok" if not retrieved_ids else "warn",
                    "id": f"retrieval_frozen:{case['id']}",
                    "detail": {"retrieved": sorted(retrieved_ids)},
                }
            )
        else:
            findings.append(
                {
                    "sev": "ok" if expected.issubset(retrieved_ids) else "error",
                    "id": f"retrieval_frozen:{case['id']}",
                    "detail": {
                        "expected": sorted(expected),
                        "retrieved": sorted(retrieved_ids),
                    },
                }
            )

    settings = load_runtime_settings()
    evaluate = build_evaluate_knowledge(
        settings, corpus_path=ROOT / "data" / "eval" / "corpus.json"
    )
    for case in cases:
        if case.get("kind") != "ask":
            continue
        resp = evaluate._retrieve.execute(  # noqa: SLF001 — spike validation
            RetrieveRequest(
                query=case["query"], retrieval_limit=int(case.get("k", 5))
            )
        )
        live_ids = [hit.chunk.source_id for hit in resp.hits]
        frozen = next(
            o for o in wa["observations"] if o["case_id"] == case["id"]
        )
        frozen_ids = [h["source_id"] for h in frozen["retrieved_contexts"]]
        expected = set(case.get("expected_source_ids") or [])
        covers = (
            True
            if case.get("expected_answer_mode") == "insufficient"
            else expected.issubset(set(live_ids))
        )
        findings.append(
            {
                "sev": "ok" if live_ids == frozen_ids else "warn",
                "id": f"bm25_repro:{case['id']}",
                "detail": {
                    "live": live_ids,
                    "frozen": frozen_ids,
                    "covers_expected": covers,
                },
            }
        )

    findings.append(
        {
            "sev": (
                "ok"
                if wb["draft"] == td_ev["frozen_draft"]
                and wb["generated_cases"] == td_ev["frozen_generated_cases"]
                else "error"
            ),
            "id": "workload_b_sync",
        }
    )
    required = set(gold_td["required_candidate_ids"])
    selected = {
        c["id"]
        for c in td_ev["frozen_draft"]["candidates"]
        if c.get("selected")
    }
    findings.append(
        {
            "sev": "ok" if required == selected else "error",
            "id": "td_candidates",
            "detail": {
                "gold": sorted(required),
                "selected": sorted(selected),
            },
        }
    )
    generated = {c["candidate_id"] for c in td_ev["frozen_generated_cases"]}
    findings.append(
        {
            "sev": "ok" if required == generated else "error",
            "id": "td_generated",
            "detail": {
                "gold": sorted(required),
                "generated": sorted(generated),
            },
        }
    )
    categories = {c["category"] for c in td_ev["frozen_draft"]["candidates"]}
    findings.append(
        {
            "sev": (
                "ok"
                if set(gold_td["required_categories"]).issubset(categories)
                else "error"
            ),
            "id": "td_categories",
            "detail": {
                "have": sorted(categories),
                "need": gold_td["required_categories"],
            },
        }
    )
    findings.append(
        {
            "sev": "critical",
            "id": "td_not_live",
            "detail": (
                "Test Design draft/cases are hand-authored synthetic fixtures; "
                "SuggestTestCandidates/GenerateTestCases not independently executed"
            ),
        }
    )
    findings.append(
        {
            "sev": "critical",
            "id": "judge_not_run",
            "detail": (
                "No live EvaluateRag Judge 3×90 reliability run; gold_rag scores "
                "must not be treated as Judge-validated"
            ),
        }
    )

    by_id = {d["source_id"]: d["content"] for d in docs}
    for case_id, sid, needle in (
        ("citation-provenance-ask", "checkout-retry", "exponential backoff"),
        ("conflicting-ask", "inventory-sla-fast", "forty seconds"),
        ("conflicting-ask", "inventory-sla-slow", "four minutes"),
        ("sd-password-reset-ask", "password-reset-srs", "15 minutes"),
        ("cross-source-ask", "payment-timeout-a", "circuit breaker"),
        ("cross-source-ask", "payment-timeout-b", "fallback queue"),
        ("unknown-source-kind-ask", "widget-sync", "nonce"),
    ):
        content = by_id.get(sid, "")
        found = needle.lower() in content.lower()
        findings.append(
            {
                "sev": "ok" if found else "error",
                "id": f"corpus_ground:{case_id}:{sid}",
                "detail": {"needle": needle, "found": found},
            }
        )

    gold_by = {c["id"]: c for c in gold_r["cases"]}
    routing_ok = True
    for case in routing["cases"]:
        expected = gold_by[case["id"]]
        decision = classify_turn(
            case["query"], signals=_signals_for(case["signals"])
        )
        kind = decision.kind.value
        ok = (
            kind == expected["expected_kind"]
            and decision.reason == expected["expected_reason"]
            and decision.workflow_hint == expected["expected_workflow_hint"]
            and bool(decision.ambiguous) == expected["expected_ambiguous"]
        )
        routing_ok = routing_ok and ok
        findings.append(
            {
                "sev": "ok" if ok else "error",
                "id": f"routing:{case['id']}",
                "detail": {
                    "expected": expected,
                    "got": {
                        "kind": kind,
                        "reason": decision.reason,
                        "hint": decision.workflow_hint,
                        "ambiguous": decision.ambiguous,
                    },
                },
            }
        )

    summary = Counter(f["sev"] for f in findings)
    return {
        "dataset_version": "kernector.spike599.v1",
        "validated_at": date.today().isoformat(),
        "summary": dict(summary),
        "gates": {
            "deterministic_routing_pass": routing_ok,
            "fixture_structure_pass": summary.get("error", 0) == 0,
            "bm25_reproducible": all(
                f["sev"] in ("ok", "warn")
                for f in findings
                if f["id"].startswith("bm25_repro:")
            ),
            "corpus_grounds_reference_claims": all(
                f["sev"] == "ok"
                for f in findings
                if f["id"].startswith("corpus_ground:")
            ),
            "independent_llm_answer": False,
            "independent_judge_reliability": False,
            "independent_test_design_llm": False,
            "ready_for_vendor_poc_compare": False,
        },
        "blocker_summary": [
            "Workload A answers are reference_answer copies (offline), not Kernector LLM generations",
            "gold_rag must not claim approved Judge/answer correctness until live capture + Judge reliability pass",
            "Workload B Test Design is synthetic; live Suggest/Generate not run",
            "Live Judge reliability (3×90) not executed; record model IDs in PROTOCOL before live runs",
        ],
        "findings": findings,
    }


def main() -> int:
    _disable_vendor_tracing()
    report = validate()
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    out = EVIDENCE_DIR / f"dataset_validation_{report['validated_at']}.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"summary": report["summary"], "gates": report["gates"]}, indent=2))
    print(f"wrote {out}")
    return 0 if report["gates"]["fixture_structure_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
