#!/usr/bin/env python3
"""Real Graphify CLI retrieval probe for #733 Config B/C cases.

Evaluation-only. Queries source-repository graphs without LLM inference.
Does not fabricate repositories or graphs.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[5]
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
for _path in (str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from contracts.dataset import load_shopnova_v1  # noqa: E402
from poc.graphify_cli import (  # noqa: E402
    build_graphify_query,
    default_graphify_bin,
    retrieve_graphify_evidence,
    select_graphify_evidence,
)

DEFAULT_GRAPHS = (
    SPIKE_EVAL / ".run" / "graphify" / "shopnova_source" / "graphify-out" / "graph.json",
    SPIKE_EVAL / ".run" / "graphify" / "erpnext_source" / "graphify-out" / "graph.json",
    SPIKE_EVAL / ".run" / "graphify" / "frappe_source" / "graphify-out" / "graph.json",
)
DEFAULT_CASE_IDS = SPIKE_EVAL / ".run" / "phase3" / "shopnova_case_ids.txt"
DEFAULT_OUTPUT = SPIKE_EVAL / ".run" / "phase3" / "graphify_retrieval_probe.json"


def _graphify_query(ticket: dict[str, Any]) -> str:
    """Build a Graphify query from the case title and a short content excerpt."""
    return build_graphify_query(ticket)


def _hit_payload(hit: Any) -> dict[str, str]:
    return {
        "label": hit.label,
        "source_file": hit.source_file,
        "location": hit.location,
        "graph": Path(hit.graph_path).parent.parent.name,
        "command": hit.command,
        "origin": hit.origin,
        "evidence_id": hit.evidence_id,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe Graphify retrieval for #733")
    parser.add_argument("--case-ids-file", default=str(DEFAULT_CASE_IDS))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--max-cases", type=int, default=None)
    parser.add_argument("--budget", type=int, default=1200)
    parser.add_argument("--depth", type=int, default=2)
    parser.add_argument(
        "--expand-affected",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Run affected expansion on the first three seed labels",
    )
    parser.add_argument(
        "--recover-registration",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Append isolated hooks.py nodes for retrieved registered files",
    )
    parser.add_argument(
        "--graphs",
        nargs="+",
        default=None,
        help="Optional graph.json paths; default is ShopNova+ERPNext+Frappe",
    )
    args = parser.parse_args()

    dataset = load_shopnova_v1()
    by_id = {str(t["source_id"]): t for t in dataset.corpus if t.get("source_id")}
    case_ids = [
        line.strip()
        for line in Path(args.case_ids_file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.max_cases is not None:
        case_ids = case_ids[: args.max_cases]

    graph_paths = [Path(path) for path in (args.graphs or DEFAULT_GRAPHS)]
    graphify_bin = default_graphify_bin(REPO)
    cases: list[dict[str, Any]] = []
    for case_id in case_ids:
        ticket = by_id[case_id]
        query = _graphify_query(ticket)
        record: dict[str, Any] = {"case_id": case_id, "query": query}
        try:
            retrieval = retrieve_graphify_evidence(
                query=query,
                graph_paths=graph_paths,
                graphify_bin=graphify_bin,
                budget=args.budget,
                depth=args.depth,
                expand_affected=args.expand_affected,
                recover_registration=args.recover_registration,
            )
            selection = select_graphify_evidence(retrieval)
            graphs_hit = sorted(
                {Path(hit.graph_path).parent.parent.name for hit in retrieval.hits}
            )
            record.update(
                {
                    "ok": True,
                    "hit_count": len(retrieval.hits),
                    "selected_hit_count": len(selection.hits),
                    "dropped_hit_count": len(selection.dropped),
                    "elapsed_ms": round(retrieval.elapsed_ms, 1),
                    "graphs_with_hits": graphs_hit,
                    "shopnova_hits": sum(
                        1
                        for hit in retrieval.hits
                        if "shopnova" in Path(hit.graph_path).parent.parent.name
                    ),
                    "hits": [_hit_payload(hit) for hit in retrieval.hits],
                    "unique_source_files": sorted(
                        {hit.source_file for hit in retrieval.hits if hit.source_file}
                    ),
                    "selected_source_files": sorted(
                        {hit.source_file for hit in selection.hits if hit.source_file}
                    ),
                    "hooks_retrieved": any(
                        hit.source_file.endswith("hooks.py") for hit in retrieval.hits
                    ),
                    "commands": list(retrieval.commands),
                }
            )
        except Exception as exc:
            record.update(
                {
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                    "hit_count": None,
                }
            )
        cases.append(record)
        print(
            json.dumps(
                {
                    "phase": "graphify_case",
                    "case_id": case_id,
                    "ok": record.get("ok"),
                    "hit_count": record.get("hit_count"),
                    "elapsed_ms": record.get("elapsed_ms"),
                    "error": record.get("error"),
                }
            ),
            flush=True,
        )

    ok_cases = [c for c in cases if c.get("ok")]
    payload = {
        "config": "graphify_retrieval_probe",
        "measured": True,
        "acceptance_grade": False,
        "label": "exploratory_graphify_cli_not_acceptance",
        "graphify_bin": str(graphify_bin),
        "graphs": [str(path) for path in graph_paths],
        "budget": args.budget,
        "depth": args.depth,
        "expand_affected": args.expand_affected,
        "recover_registration": args.recover_registration,
        "corpus_sha256": dataset.corpus_sha256,
        "integrity_status": dataset.integrity_status,
        "case_count": len(cases),
        "successful_cases": len(ok_cases),
        "cases_with_hits": sum(1 for c in ok_cases if (c.get("hit_count") or 0) > 0),
        "cases_with_shopnova_hits": sum(
            1 for c in ok_cases if (c.get("shopnova_hits") or 0) > 0
        ),
        "mean_hit_count": (
            round(sum(c["hit_count"] for c in ok_cases) / len(ok_cases), 3)
            if ok_cases
            else None
        ),
        "cases": cases,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "precision": None,
        "recall": None,
        "f1": None,
    }
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"phase": "done", "output": str(out), "successful_cases": len(ok_cases)}))
    return 0 if len(ok_cases) == len(cases) else 2


if __name__ == "__main__":
    raise SystemExit(main())
