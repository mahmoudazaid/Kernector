#!/usr/bin/env python3
"""Replay saved Config A predictions against the fixed citation index (#734).

Does not call the LLM. Reuses original prediction payloads from an immutable
baseline results file and re-validates citations with catalog-canonical
``supports_targets`` / source-type kinds.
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

from contracts.citation_validation import (  # noqa: E402
    diagnose_prediction_citations,
    summarize_citation_validity,
)
from contracts.dataset import load_shopnova_v1  # noqa: E402
from contracts.outcomes import classify_case_outcome, summarize_outcomes  # noqa: E402
from contracts.predictions import PredictedImpact  # noqa: E402

# Import citation-context builder from the exploratory harness.
from run_config_a_exploratory import (  # noqa: E402
    WORKSPACE_ID,
    _citation_context_for_case,
    _identity_map_for_corpus,
    _json_safe,
    _select_tickets_for_index,
)

DEFAULT_BASELINE = (
    SPIKE_DOCS / "deliverables" / "config_a_exploratory_results.json"
)
DEFAULT_OUTPUT = (
    SPIKE_DOCS / "deliverables" / "config_a_citation_replay_results.json"
)


def _impacts_from_prediction(prediction: dict[str, Any]) -> list[PredictedImpact]:
    out: list[PredictedImpact] = []
    for raw in prediction.get("impacts") or []:
        if not isinstance(raw, dict):
            continue
        refs = raw.get("evidence_refs") or []
        if not isinstance(refs, (list, tuple)):
            refs = []
        out.append(
            PredictedImpact(
                kind=str(raw.get("kind") or ""),
                target_id=str(raw.get("target_id") or ""),
                evidence_refs=tuple(str(r) for r in refs),
                confidence=raw.get("confidence"),
            )
        )
    return out


def replay_case(
    *,
    case: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
    identity,
    evidence_cutoff_at: str,
    project_id: str,
    indexed_source_ids: frozenset[str] | None = None,
) -> dict[str, Any]:
    case_id = str(case["case_id"])
    ticket = by_id[case_id]
    prediction = dict(case.get("prediction") or {})
    citation_ctx = _citation_context_for_case(
        workspace_id=WORKSPACE_ID,
        project_id=project_id,
        evidence_cutoff_at=evidence_cutoff_at,
        ticket=ticket,
        by_id=by_id,
        identity=identity,
        indexed_source_ids=indexed_source_ids,
    )
    impacts = _impacts_from_prediction(prediction)
    diagnoses = diagnose_prediction_citations(impacts, context=citation_ctx)
    summary = summarize_citation_validity(diagnoses)
    claim_diagnoses = [
        {
            "target_id": d.target_id,
            "kind": d.kind,
            "valid": d.valid,
            "error": d.error,
        }
        for d in diagnoses
    ]
    record = {
        **{k: v for k, v in case.items() if k != "prediction"},
        "prediction": {
            **prediction,
            "citations_valid": summary.case_valid,
            "claim_citation_valid": summary.claim_valid_count,
            "claim_citation_total": summary.claim_total,
        },
        "status": case.get("status") or "ok",
        "citations_valid": summary.case_valid,
        "citation_error": next(
            (d.error for d in diagnoses if d.error),
            None,
        ),
        "claim_citation_valid": summary.claim_valid_count,
        "claim_citation_total": summary.claim_total,
        "claim_diagnoses": claim_diagnoses,
        "impact_count": len(impacts),
        "replay": True,
        "baseline_citations_valid": case.get("citations_valid"),
        "baseline_citation_error": case.get("citation_error"),
    }
    record["outcome"] = classify_case_outcome(record)
    return record


def run(args: argparse.Namespace) -> int:
    baseline_path = Path(args.baseline).expanduser().resolve()
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    dataset = load_shopnova_v1()
    by_id = {str(t["source_id"]): t for t in dataset.corpus if t.get("source_id")}
    identity = _identity_map_for_corpus(by_id)
    project_id = str(baseline.get("project_id") or "replay-project")
    # Use a late cutoff so temporal checks match exploratory (revision ≤ now).
    evidence_cutoff_at = (
        datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    index_meta = baseline.get("index_meta") or baseline.get("index") or {}
    indexed_ids = index_meta.get("indexed_source_ids")
    if indexed_ids:
        indexed_source_ids = frozenset(str(x) for x in indexed_ids)
    else:
        # Reconstruct the original 50-doc selection from case ids + max_docs.
        case_ids = tuple(
            str(c["case_id"]) for c in (baseline.get("cases") or [])
        )
        cfg = baseline.get("config")
        cfg_max = cfg.get("max_docs") if isinstance(cfg, dict) else None
        max_docs = int(
            cfg_max or index_meta.get("requested_documents") or 50
        )
        selected = _select_tickets_for_index(
            corpus=list(dataset.corpus),
            case_ids=case_ids,
            max_docs=max_docs,
        )
        indexed_source_ids = frozenset(
            str(t["source_id"]) for t in selected if t.get("source_id")
        )

    replayed: list[dict[str, Any]] = []
    for case in baseline.get("cases") or []:
        case_id = str(case["case_id"])
        if case_id not in by_id:
            replayed.append(
                {
                    **case,
                    "status": "execution_failure",
                    "execution_failure": True,
                    "error": f"case not in corpus: {case_id}",
                    "outcome": "execution_failure",
                    "replay": True,
                }
            )
            continue
        replayed.append(
            replay_case(
                case=case,
                by_id=by_id,
                identity=identity,
                evidence_cutoff_at=evidence_cutoff_at,
                project_id=project_id,
                indexed_source_ids=indexed_source_ids,
            )
        )

    summary = summarize_outcomes(replayed)
    comparison = []
    for before, after in zip(baseline.get("cases") or [], replayed, strict=False):
        comparison.append(
            {
                "case_id": after.get("case_id"),
                "baseline_citations_valid": before.get("citations_valid"),
                "replay_citations_valid": after.get("citations_valid"),
                "baseline_citation_error": before.get("citation_error"),
                "replay_citation_error": after.get("citation_error"),
                "impact_count": after.get("impact_count"),
                "claim_citation_valid": after.get("claim_citation_valid"),
                "claim_citation_total": after.get("claim_citation_total"),
                "outcome": after.get("outcome"),
                "changed": before.get("citations_valid") != after.get("citations_valid"),
            }
        )

    payload = {
        "spike": "734-planning-time-change-impact",
        "config": "A",
        "mode": "exploratory_citation_replay",
        "exploratory": True,
        "measured": False,
        "acceptance_grade": False,
        "baseline_path": str(baseline_path),
        "dataset": {
            "root": str(dataset.root),
            "corpus_sha256": dataset.corpus_sha256,
            "item_count": len(dataset.corpus),
            "integrity_status": dataset.integrity_status,
        },
        "providers": baseline.get("providers"),
        "pins": baseline.get("pins"),
        "index": baseline.get("index"),
        "cases": replayed,
        "summary": summary,
        "comparison_vs_baseline": comparison,
        "generated_at": datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z"),
        "note": (
            "Identical saved predictions re-validated with catalog-canonical "
            "citation index; no new LLM calls."
        ),
    }

    out_path = Path(args.output).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(_json_safe(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "phase": "done",
                "output": str(out_path),
                "summary": summary,
                "changed_cases": [c["case_id"] for c in comparison if c["changed"]],
            }
        ),
        flush=True,
    )
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Replay Config A predictions against fixed citation index"
    )
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE))
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    raise SystemExit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
