#!/usr/bin/env python3
"""Replay historical Config A/B/C outputs against the unchanged citation validator.

Does not call the LLM. Distinguishes validator strictness from later quality
changes. Config B/C stored Graphify hits are truncated to the first 25 records.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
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

import run_config_a_exploratory as config_a  # noqa: E402
from contracts.citation_validation import (  # noqa: E402
    CitationContext,
    diagnose_prediction_citations,
    summarize_citation_validity,
)
from contracts.dataset import load_shopnova_v1  # noqa: E402
from contracts.predictions import (  # noqa: E402
    PredictedImpact,
    PredictionContractError,
    validate_prediction,
)
from poc.graphify_cli import (  # noqa: E402
    GraphifyHit,
    GraphifyRetrieval,
    merge_graphify_citation_evidence,
)
from poc.impact_reasoner import parse_impact_answer  # noqa: E402

DEFAULT_A = SPIKE_EVAL / ".run" / "phase3" / "post_fix" / "config_a_shopnova.json"
DEFAULT_B = SPIKE_EVAL / ".run" / "phase3" / "post_recovery" / "config_b_shopnova.json"
DEFAULT_C = SPIKE_EVAL / ".run" / "phase3" / "post_recovery" / "config_c_shopnova.json"
DEFAULT_OUT = SPIKE_EVAL / ".run" / "phase3" / "t50u" / "citation_replay_abc.json"


def _impacts(prediction: dict[str, Any]) -> list[PredictedImpact]:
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


def _looks_like_graphify_or_path(value: str) -> bool:
    text = value.strip()
    if "|" in text and "/" in text:
        return True
    lowered = text.lower()
    return any(
        token in lowered
        for token in (".py", ".js", "/", "hooks.py", "doctype")
    ) and not text.startswith("shopnova-eval/")


def _classify_rejected(rejected: str, *, case_id: str, config: str) -> str:
    pins = {
        "config": config,
        "adapter_version": "replay",
        "model_id": "replay",
        "model_version": "replay",
    }
    parsed = parse_impact_answer(
        rejected,
        case_id=case_id,
        adapter_version="replay",
        pins=pins,
    )
    try:
        payload = json.loads(rejected)
    except json.JSONDecodeError:
        return "unparseable_json"
    if not isinstance(payload, dict):
        return "rejected_payload_not_object"
    raw = {
        "case_id": case_id,
        "config": config,
        "adapter_version": "replay",
        "pins": pins,
        "impacts": payload.get("impacts", []),
        "abstained_dimensions": payload.get("abstained_dimensions", []),
        "unsupported_dimensions": payload.get("unsupported_dimensions", []),
        "no_impact": payload.get("no_impact", False),
        "product_gaps": payload.get("product_gaps", []),
    }
    try:
        validate_prediction(raw)
    except PredictionContractError as exc:
        return f"contract:{exc}"
    gaps = parsed.get("product_gaps") or []
    if "invalid_model_answer" in gaps:
        return "invalid_model_answer"
    graphify_targets = [
        str(item.get("target_id") or "")
        for item in (payload.get("impacts") or [])
        if isinstance(item, dict) and _looks_like_graphify_or_path(str(item.get("target_id") or ""))
    ]
    if graphify_targets:
        return "graphify_or_path_target_id"
    return "unknown_invalid"


def _stored_graphify_retrieval(case: dict[str, Any]) -> GraphifyRetrieval:
    graphify = case.get("graphify") or {}
    hits: list[GraphifyHit] = []
    for raw in graphify.get("hits") or []:
        if not isinstance(raw, dict):
            continue
        repo_id = str(raw.get("graph") or "")
        hits.append(
            GraphifyHit(
                label=str(raw.get("label") or ""),
                source_file=str(raw.get("source_file") or ""),
                location=str(raw.get("location") or ""),
                graph_path=f"/eval/{repo_id}/graphify-out/graph.json",
                command="stored",
                repo_id=repo_id,
            )
        )
    return GraphifyRetrieval(
        query=str(graphify.get("query") or ""),
        hits=tuple(hits),
        raw_outputs=(),
        commands=(),
        elapsed_ms=float(graphify.get("elapsed_ms") or 0.0),
    )


def _citation_context(
    *,
    case: dict[str, Any],
    config: str,
    by_id: dict[str, dict[str, Any]],
    identity: Any,
    project_id: str,
    indexed_source_ids: frozenset[str] | None,
    evidence_cutoff_at: str,
) -> CitationContext:
    ticket = by_id[str(case["case_id"])]
    context = config_a._citation_context_for_case(
        workspace_id=config_a.WORKSPACE_ID,
        project_id=project_id,
        evidence_cutoff_at=evidence_cutoff_at,
        ticket=ticket,
        by_id=by_id,
        identity=identity,
        indexed_source_ids=indexed_source_ids,
    )
    if config in {"B", "C"}:
        context = merge_graphify_citation_evidence(
            context,
            _stored_graphify_retrieval(case),
            revision_at="2023-01-01T00:00:00Z",
        )
    return context


def _indexed_ids(baseline: dict[str, Any], dataset: Any) -> frozenset[str]:
    index_meta = baseline.get("index_meta") or baseline.get("index") or {}
    indexed_ids = index_meta.get("indexed_source_ids")
    if indexed_ids:
        return frozenset(str(x) for x in indexed_ids)
    case_ids = tuple(str(c["case_id"]) for c in (baseline.get("cases") or []))
    selected = config_a._select_tickets_for_index(
        corpus=list(dataset.corpus),
        case_ids=case_ids,
        max_docs=int(index_meta.get("requested_documents") or 589),
    )
    return frozenset(str(t["source_id"]) for t in selected if t.get("source_id"))


def replay_config(
    *,
    config: str,
    baseline_path: Path,
    dataset: Any,
    by_id: dict[str, dict[str, Any]],
    identity: Any,
) -> dict[str, Any]:
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    project_id = str(baseline.get("project_id") or "replay-project")
    cutoff = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    indexed = _indexed_ids(baseline, dataset) if config != "C" else None
    cases: list[dict[str, Any]] = []
    invalid_reasons: Counter[str] = Counter()
    graphify_target_claims = 0
    path_like_targets = 0
    claim_valid = 0
    claim_total = 0
    case_valid = 0
    invalid = 0
    citation_fail = 0
    truncated = 0
    rag_fallback = 0
    for case in baseline.get("cases") or []:
        case_id = str(case.get("case_id"))
        prediction = dict(case.get("prediction") or {})
        rejected = prediction.get("rejected_answer")
        record: dict[str, Any] = {
            "case_id": case_id,
            "baseline_citations_valid": case.get("citations_valid"),
            "baseline_citation_error": case.get("citation_error"),
            "query_truncated": bool(case.get("query_truncated")),
            "rag_fallback_used": case.get("rag_fallback_used"),
        }
        if case.get("query_truncated"):
            truncated += 1
        if case.get("rag_fallback_used"):
            rag_fallback += 1
        if rejected:
            invalid += 1
            reason = _classify_rejected(str(rejected), case_id=case_id, config=config)
            invalid_reasons[reason] += 1
            record["invalid_reason"] = reason
            try:
                payload = json.loads(str(rejected))
            except json.JSONDecodeError:
                payload = {}
            for item in payload.get("impacts") or []:
                if not isinstance(item, dict):
                    continue
                target = str(item.get("target_id") or "")
                if _looks_like_graphify_or_path(target):
                    path_like_targets += 1
                    if "|" in target:
                        graphify_target_claims += 1
            cases.append(record)
            continue
        impacts = _impacts(prediction)
        if config == "C":
            # Graphify-only: Jira index is unused; Graphify IDs still cannot support Jira kinds.
            context = _citation_context(
                case=case,
                config=config,
                by_id=by_id,
                identity=identity,
                project_id=project_id,
                indexed_source_ids=None,
                evidence_cutoff_at=cutoff,
            )
        else:
            context = _citation_context(
                case=case,
                config=config,
                by_id=by_id,
                identity=identity,
                project_id=project_id,
                indexed_source_ids=indexed,
                evidence_cutoff_at=cutoff,
            )
        diagnoses = diagnose_prediction_citations(impacts, context=context)
        summary = summarize_citation_validity(diagnoses)
        claim_valid += summary.claim_valid_count
        claim_total += summary.claim_total
        if summary.case_valid:
            case_valid += 1
        elif impacts:
            citation_fail += 1
        for impact in impacts:
            if _looks_like_graphify_or_path(impact.target_id):
                path_like_targets += 1
                if "|" in impact.target_id:
                    graphify_target_claims += 1
        record.update(
            {
                "replay_citations_valid": summary.case_valid,
                "claim_citation_valid": summary.claim_valid_count,
                "claim_citation_total": summary.claim_total,
                "citation_errors": [d.error for d in diagnoses if d.error],
            }
        )
        cases.append(record)
    stored_hit_counts = [
        len((case.get("graphify") or {}).get("hits") or [])
        for case in baseline.get("cases") or []
    ]
    full_hit_counts = [
        int((case.get("graphify") or {}).get("hit_count") or 0)
        for case in baseline.get("cases") or []
    ]
    return {
        "config": config,
        "baseline": str(baseline_path),
        "case_count": len(baseline.get("cases") or []),
        "invalid_model_response": invalid,
        "invalid_reasons": dict(invalid_reasons),
        "claim_citation_valid": claim_valid,
        "claim_citation_total": claim_total,
        "case_citation_valid": case_valid,
        "citation_validation_failure": citation_fail,
        "query_truncated_cases": truncated,
        "rag_fallback_used_cases": rag_fallback,
        "graphify_target_claims": graphify_target_claims,
        "path_like_target_claims": path_like_targets,
        "stored_hit_truncated_to_25": bool(stored_hit_counts)
        and max(stored_hit_counts or [0]) <= 25
        and any(full > 25 for full in full_hit_counts),
        "cases": cases,
        "validator_unchanged": True,
        "acceptance_grade": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay historical A/B/C citations")
    parser.add_argument("--config-a", default=str(DEFAULT_A))
    parser.add_argument("--config-b", default=str(DEFAULT_B))
    parser.add_argument("--config-c", default=str(DEFAULT_C))
    parser.add_argument("--output", default=str(DEFAULT_OUT))
    args = parser.parse_args()
    dataset = load_shopnova_v1()
    by_id = {str(t["source_id"]): t for t in dataset.corpus if t.get("source_id")}
    identity = config_a._identity_map_for_corpus(by_id)
    payload = {
        "label": "historical_replay_same_validator",
        "acceptance_grade": False,
        "A": replay_config(
            config="A",
            baseline_path=Path(args.config_a),
            dataset=dataset,
            by_id=by_id,
            identity=identity,
        ),
        "B": replay_config(
            config="B",
            baseline_path=Path(args.config_b),
            dataset=dataset,
            by_id=by_id,
            identity=identity,
        ),
        "C": replay_config(
            config="C",
            baseline_path=Path(args.config_c),
            dataset=dataset,
            by_id=by_id,
            identity=identity,
        ),
    }
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = {
        key: {
            k: payload[key][k]
            for k in (
                "claim_citation_valid",
                "claim_citation_total",
                "invalid_model_response",
                "citation_validation_failure",
                "query_truncated_cases",
                "invalid_reasons",
                "graphify_target_claims",
                "stored_hit_truncated_to_25",
            )
        }
        for key in ("A", "B", "C")
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
