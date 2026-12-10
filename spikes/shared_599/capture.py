"""Capture shared #599 workload outputs (vendor-neutral).

Offline mode (default) freezes Workload A answers from ``reference_answer`` and
BM25-retrieved contexts so #680 / #681 share identical inputs without live keys.

Live mode uses ``live_observed_rag_session`` when answer RAG is configured;
record model IDs in PROTOCOL before running.

Environment:
    LANGSMITH_TRACING=false
    LANGCHAIN_TRACING_V2=false
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "data" / "eval" / "spikes" / "599" / "outputs"
CASES_PATH = ROOT / "data" / "eval" / "cases.json"
CORPUS_PATH = ROOT / "data" / "eval" / "corpus.json"


def _disable_vendor_tracing() -> None:
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"


def capture_workload_a_offline() -> dict[str, Any]:
    """Freeze ask-case answers from reference_answer + offline BM25 contexts."""
    from application.contracts import RetrieveRequest
    from composition.container import load_runtime_settings
    from composition.evaluate import build_evaluate_knowledge

    settings = load_runtime_settings()
    evaluate = build_evaluate_knowledge(settings, corpus_path=CORPUS_PATH)
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    ask_cases = [c for c in cases if c.get("kind") == "ask"]

    observations: list[dict[str, Any]] = []
    for raw in ask_cases:
        response = evaluate._retrieve.execute(  # noqa: SLF001 — spike capture only
            RetrieveRequest(query=raw["query"], retrieval_limit=int(raw.get("k", 5)))
        )
        hits = []
        for hit in response.hits:
            chunk = hit.chunk
            ref = chunk.reference
            hits.append(
                {
                    "source_id": chunk.source_id,
                    "source_type": ref.source_type,
                    "chunk_index": chunk.index,
                    "score": float(hit.score),
                    "text": chunk.content,
                }
            )
        observations.append(
            {
                "case_id": raw["id"],
                "case_class": raw.get("case_class"),
                "slice": raw.get("slice"),
                "query": raw["query"],
                "reference_answer": raw.get("reference_answer"),
                "answer": raw.get("reference_answer") or "",
                "expected_answer_mode": raw.get("expected_answer_mode"),
                "expected_citations": raw.get("expected_citations") or [],
                "retrieved_contexts": hits,
                "answer_source": "reference_answer",
                "retrieval": "bm25_offline",
            }
        )
    return {
        "dataset_version": "kernector.spike599.v1",
        "mode": "offline",
        "workload": "A",
        "observations": observations,
    }


def capture_workload_b_synthetic() -> dict[str, Any]:
    """Copy synthetic Test Design draft from evidence fixture into outputs."""
    evidence_path = ROOT / "data" / "eval" / "spikes" / "599" / "test_design_evidence.json"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    return {
        "dataset_version": "kernector.spike599.v1",
        "mode": "synthetic",
        "workload": "B",
        "draft": evidence["frozen_draft"],
        "generated_cases": evidence["frozen_generated_cases"],
        "note": (
            "Candidates pre-selected and draft marked ready before generate. "
            "Live SuggestTestCandidates/GenerateTestCases optional when keys exist."
        ),
    }


def main() -> int:
    _disable_vendor_tracing()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=("offline", "live"),
        default="offline",
        help="offline freezes reference answers; live requires configured RAG",
    )
    args = parser.parse_args()
    if args.mode == "live":
        raise SystemExit(
            "live capture requires operator-configured System AI Settings; "
            "record model IDs in PROTOCOL.md first, then extend this script"
        )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    workload_a = capture_workload_a_offline()
    (OUT_DIR / "workload_a.json").write_text(
        json.dumps(workload_a, indent=2) + "\n", encoding="utf-8"
    )
    workload_b = capture_workload_b_synthetic()
    (OUT_DIR / "workload_b.json").write_text(
        json.dumps(workload_b, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {OUT_DIR / 'workload_a.json'}")
    print(f"wrote {OUT_DIR / 'workload_b.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
