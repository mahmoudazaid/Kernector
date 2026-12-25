#!/usr/bin/env python3
"""Execute #733 t61u Graphify and oasdiff evaluation variants.

Evaluation-only. Does not change production Graphify integration or the ADR 0021
mapper. Private specification bodies are not printed. Acceptance stays
INCONCLUSIVE without frozen dual-reviewed ground truth.
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[5]
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(SCRIPTS), str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from contracts.dataset import load_shopnova_v1  # noqa: E402
from diagnose_openapi_public import diagnose_pairs, diagnose_specs  # noqa: E402
from poc.code_dependency_evidence import records_from_hits  # noqa: E402
from poc.config_d.runtime import build_product_callables, require_oasdiff_runtime  # noqa: E402
from poc.deterministic_deps import index_source_roots, retrieve_deterministic  # noqa: E402
from poc.graphify_cli import (  # noqa: E402
    build_graphify_query,
    default_graphify_bin,
    select_graphify_evidence,
)
from poc.graphify_eval_variants import GraphSet, retrieve_variant  # noqa: E402
from poc.oasdiff_eval_policy import (  # noqa: E402
    POLICY_VERSION,
    classify_change_ids,
    classify_engine_findings,
)
from poc.structural_openapi import compare_openapi  # noqa: E402
from score_graphify_standalone import score_probe  # noqa: E402
from infrastructure.contract_change.classify import classify_oasdiff_result  # noqa: E402
from infrastructure.contract_change.runner import OfflineOasdiffRunner  # noqa: E402

OUT = SPIKE_EVAL / ".run" / "phase3" / "t61u"
CASE_IDS = SPIKE_EVAL / ".run" / "phase3" / "shopnova_case_ids.txt"
LABELS = (
    SPIKE_EVAL
    / "deliverables"
    / "733"
    / "rca"
    / "graphify"
    / "graphify_standalone_after_recovery_score.json"
)
PUBLIC = REPO / "data" / "eval" / "datasets" / "openapi" / "v1"
PUBLIC_GROUND_TRUTH = (
    REPO / "data" / "eval" / "benchmarks" / "api_contract" / "v1" / "ground_truth.json"
)
CONTROLLED_SUMMARY = SPIKE_EVAL / ".run" / "phase3" / "t50u" / "real_api_controlled_changes_summary.json"
PRIVATE_RAW = REPO / "data" / "eval" / "private" / "oie-orange-v1" / "raw"
PRIVATE_CONTROLLED = REPO / "data" / "eval" / "private" / "oie-orange-v1" / "real_api_controlled_changes"
GRAPHS = GraphSet(
    shopnova=SPIKE_EVAL / ".run" / "graphify" / "shopnova_source" / "graphify-out" / "graph.json",
    erpnext=SPIKE_EVAL / ".run" / "graphify" / "erpnext_source" / "graphify-out" / "graph.json",
    frappe=SPIKE_EVAL / ".run" / "graphify" / "frappe_source" / "graphify-out" / "graph.json",
)
SOURCE_ROOTS = {
    "shopnova": Path("/Users/oie/development/shopnova-erp/apps/shopnova"),
    "erpnext": Path(
        "/Users/oie/development/shopnova-erp/frappe_docker/development/frappe-bench/apps/erpnext"
    ),
    "frappe": Path(
        "/Users/oie/development/shopnova-erp/frappe_docker/development/frappe-bench/apps/frappe"
    ),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _rss_mb() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return round(usage / (1024 * 1024), 2)
    return round(usage / 1024, 2)


def _cpu_seconds() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return round(usage.ru_utime + usage.ru_stime, 3)


def freeze_split() -> dict[str, Any]:
    """Freeze the tuning/held-out split from case IDs before scoring.

    Returns:
        dict[str, Any]: Frozen split payload.
    """
    ids = [
        line.strip()
        for line in CASE_IDS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    payload = {
        "frozen_at": _now(),
        "source": str(CASE_IDS),
        "tuning_case_ids": ids[:15],
        "held_out_case_ids": ids[15:],
        "policy": "First 15 ShopNova case IDs are tuning; remaining 15 are held-out.",
        "labels_not_used_to_choose_split": True,
        "acceptance_grade": False,
    }
    _write(OUT / "split.json", payload)
    return payload


def _load_cases() -> tuple[Any, list[str], dict[str, dict[str, Any]]]:
    dataset = load_shopnova_v1()
    by_id = {str(t["source_id"]): t for t in dataset.corpus if t.get("source_id")}
    ids = [
        line.strip()
        for line in CASE_IDS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return dataset, ids, by_id


def _repo_from_id(repo_id: str) -> str:
    return str(repo_id or "").replace("_source", "")


def _canon_file(path: str, repo_id: str = "") -> str:
    text = str(path or "").replace("\\", "/").lstrip("./")
    if text.startswith(("shopnova/", "erpnext/", "frappe/")):
        return text
    repo = _repo_from_id(repo_id)
    if repo and text:
        return f"{repo}/{text}"
    return text


def _canon_files(paths: list[Any], hits: list[dict[str, Any]] | None = None) -> list[str]:
    repo_by_file = {}
    for hit in hits or []:
        source = str(hit.get("source_file") or "")
        if source:
            repo_by_file[source] = str(hit.get("repo_id") or "")
    return sorted({_canon_file(str(item), repo_by_file.get(str(item), "")) for item in paths if item})


def _subset_score(
    probe: dict[str, Any],
    labels: dict[str, Any],
    case_ids: list[str],
    *,
    file_field: str = "unique_source_files",
) -> dict[str, Any]:
    wanted = set(case_ids)
    cases = []
    for case in probe.get("cases") or []:
        if case.get("case_id") not in wanted:
            continue
        files = list(case.get(file_field) or case.get("unique_source_files") or [])
        cases.append({**case, "unique_source_files": files})
    return score_probe(
        {"cases": cases},
        {"cases": [c for c in labels.get("cases") or [] if c.get("case_id") in wanted]},
    )


def _metrics_block(scored: dict[str, Any]) -> dict[str, Any]:
    return {
        "precision": scored.get("retrieval_precision"),
        "recall": scored.get("retrieval_recall"),
        "f1": scored.get("retrieval_f1"),
        "false_positive": scored.get("false_positive"),
        "false_negative": scored.get("false_negative"),
        "true_positive": scored.get("true_positive"),
        "mean_hit_count": scored.get("mean_hit_count"),
        "mean_elapsed_ms": scored.get("mean_elapsed_ms"),
    }


def _miss_class(path: str) -> str:
    if path.startswith(("erpnext/", "frappe/")):
        return "cross_repository"
    if path.endswith("hooks.py"):
        return "framework_hooks"
    if path.endswith(".js"):
        return "javascript"
    if path.endswith(".py"):
        return "python"
    return "other"


def _relationship_metrics(scored: dict[str, Any]) -> dict[str, Any]:
    missed: dict[str, int] = {}
    remaining: list[dict[str, Any]] = []
    direct_tp = direct_fn = cross_tp = cross_fn = 0
    for case in scored.get("cases") or []:
        if case.get("status") != "APPLICABLE":
            continue
        expected = [str(item) for item in (case.get("expected_files") or [])]
        hits = set(case.get("retrieved_expected_hits") or [])
        missing = [str(item) for item in (case.get("missing_from_retrieval") or [])]
        for path in expected:
            is_cross = path.startswith(("erpnext/", "frappe/"))
            if path in hits:
                if is_cross:
                    cross_tp += 1
                else:
                    direct_tp += 1
            elif is_cross:
                cross_fn += 1
            else:
                direct_fn += 1
        for path in missing:
            kind = _miss_class(path)
            missed[kind] = missed.get(kind, 0) + 1
        if missing:
            remaining.append({"case_id": case.get("case_id"), "missing": missing})
    return {
        "direct_true_positive": direct_tp,
        "direct_false_negative": direct_fn,
        "direct_recall": None
        if direct_tp + direct_fn == 0
        else round(direct_tp / (direct_tp + direct_fn), 4),
        "cross_repository_true_positive": cross_tp,
        "cross_repository_false_negative": cross_fn,
        "cross_repository_recall": None
        if cross_tp + cross_fn == 0
        else round(cross_tp / (cross_tp + cross_fn), 4),
        "missed_by_class": missed,
        "remaining_misses": remaining,
    }


def _score_variant(probe: dict[str, Any], labels: dict[str, Any], split: dict[str, Any]) -> dict[str, Any]:
    retrieval = score_probe(probe, labels)
    selected_probe = {
        **probe,
        "cases": [
            {
                **case,
                "unique_source_files": list(case.get("selected_source_files") or []),
                "hit_count": len(case.get("selected_source_files") or []),
            }
            for case in probe.get("cases") or []
        ],
    }
    selected = score_probe(selected_probe, labels)
    discarded = []
    for case in probe.get("cases") or []:
        retrieved = set(case.get("unique_source_files") or [])
        selected_files = set(case.get("selected_source_files") or [])
        discarded.append(len(retrieved - selected_files))
    return {
        "retrieval": _metrics_block(retrieval),
        "selected": _metrics_block(selected),
        "tuning_retrieval": _metrics_block(_subset_score(probe, labels, split["tuning_case_ids"])),
        "held_out_retrieval": _metrics_block(
            _subset_score(probe, labels, split["held_out_case_ids"])
        ),
        "held_out_selected": _metrics_block(
            _subset_score(
                probe, labels, split["held_out_case_ids"], file_field="selected_source_files"
            )
        ),
        "mean_selected_file_count": round(
            sum(len(case.get("selected_source_files") or []) for case in probe.get("cases") or [])
            / max(1, len(probe.get("cases") or [])),
            3,
        ),
        "mean_files_discarded_by_selection": round(sum(discarded) / max(1, len(discarded)), 3),
        "relationships": _relationship_metrics(retrieval),
        "acceptance_grade": False,
        "dual_reviewed": False,
    }


def run_graphify_variant(variant: str, split: dict[str, Any]) -> dict[str, Any]:
    """Run one Graphify variant over the 30 ShopNova diagnostic cases.

    Args:
        variant (str): ``G1``–``G5``.
        split (dict[str, Any]): Frozen tuning/held-out split.

    Returns:
        dict[str, Any]: Probe payload with exploratory scores.
    """
    dataset, ids, by_id = _load_cases()
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    graphify_bin = default_graphify_bin(REPO)
    cases: list[dict[str, Any]] = []
    started = time.perf_counter()
    cpu_before = _cpu_seconds()
    rss_before = _rss_mb()
    for case_id in ids:
        ticket = by_id[case_id]
        query = build_graphify_query(ticket)
        record: dict[str, Any] = {"case_id": case_id}
        try:
            retrieval, meta = retrieve_variant(
                variant=variant,
                query=query,
                graphs=GRAPHS,
                graphify_bin=graphify_bin,
            )
            selection = select_graphify_evidence(retrieval)
            dropped_reasons: dict[str, int] = {}
            for _eid, reason in selection.dropped:
                dropped_reasons[reason] = dropped_reasons.get(reason, 0) + 1
            hits = [
                {
                    "label": hit.label,
                    "source_file": _canon_file(hit.source_file, hit.repo_id),
                    "location": hit.location,
                    "repo_id": hit.repo_id,
                    "origin": hit.origin,
                    "relation": hit.relation,
                }
                for hit in retrieval.hits
            ]
            unique_files = _canon_files(
                [hit.source_file for hit in retrieval.hits if hit.source_file],
                hits,
            )
            selected_files = _canon_files(
                [hit.source_file for hit in selection.hits if hit.source_file],
                hits,
            )
            record.update(
                {
                    "ok": True,
                    "hit_count": len(retrieval.hits),
                    "selected_hit_count": len(selection.hits),
                    "dropped_hit_count": len(selection.dropped),
                    "dropped_reasons": dropped_reasons,
                    "elapsed_ms": round(retrieval.elapsed_ms, 1),
                    "unique_source_files": unique_files,
                    "selected_source_files": selected_files,
                    "hooks_retrieved": any(item.endswith("hooks.py") for item in unique_files),
                    "graphs_with_hits": sorted({hit.repo_id for hit in retrieval.hits if hit.repo_id}),
                    "expansion": meta,
                    "hits": hits,
                    "code_dependency_evidence_count": len(
                        records_from_hits(
                            hits,
                            revisions={
                                "shopnova_source": "",
                                "erpnext_source": "",
                                "frappe_source": "",
                            },
                        )
                    ),
                }
            )
        except Exception as exc:  # noqa: BLE001
            record.update({"ok": False, "error": f"{type(exc).__name__}: {exc}", "hit_count": None})
        cases.append(record)
        print(
            json.dumps(
                {
                    "phase": "graphify_variant_case",
                    "variant": variant,
                    "case_id": case_id,
                    "ok": record.get("ok"),
                    "hit_count": record.get("hit_count"),
                    "elapsed_ms": record.get("elapsed_ms"),
                }
            ),
            flush=True,
        )
    probe = {
        "variant": variant,
        "acceptance_grade": False,
        "corpus_sha256": dataset.corpus_sha256,
        "integrity_status": dataset.integrity_status,
        "case_count": len(cases),
        "successful_cases": sum(1 for case in cases if case.get("ok")),
        "cases": cases,
        "generated_at": _now(),
        "wall_ms": round((time.perf_counter() - started) * 1000.0, 1),
        "cpu_seconds": round(_cpu_seconds() - cpu_before, 3),
        "max_rss_mb": _rss_mb(),
        "rss_before_mb": rss_before,
        "graph_storage_bytes": {
            "shopnova": GRAPHS.shopnova.stat().st_size,
            "erpnext": GRAPHS.erpnext.stat().st_size,
            "frappe": GRAPHS.frappe.stat().st_size,
        },
    }
    probe["scores"] = _score_variant(probe, labels, split)
    _write(OUT / f"{variant.lower()}_probe.json", probe)
    _write(OUT / f"{variant.lower()}_score.json", probe["scores"])
    return probe


def run_g6(split: dict[str, Any]) -> dict[str, Any]:
    """Index source trees and score deterministic extraction without Graphify.

    Args:
        split (dict[str, Any]): Frozen tuning/held-out split.

    Returns:
        dict[str, Any]: Probe payload with exploratory scores.
    """
    _dataset, ids, by_id = _load_cases()
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    cpu_before = _cpu_seconds()
    index = index_source_roots(SOURCE_ROOTS)
    cases: list[dict[str, Any]] = []
    for case_id in ids:
        query = build_graphify_query(by_id[case_id])
        result = retrieve_deterministic(index, query, max_files=40, max_retrieve=80)
        unique_files = _canon_files(list(result["unique_source_files"]))
        selected_files = _canon_files(list(result["selected_source_files"]))
        cases.append(
            {
                "case_id": case_id,
                "ok": True,
                "hit_count": result["hit_count"],
                "selected_hit_count": result["selected_hit_count"],
                "discarded_by_selection_count": result["discarded_by_selection_count"],
                "elapsed_ms": result["elapsed_ms"],
                "unique_source_files": unique_files,
                "selected_source_files": selected_files,
                "hooks_retrieved": any(item.endswith("hooks.py") for item in unique_files),
                "hits": result["hits"],
            }
        )
        print(
            json.dumps(
                {
                    "phase": "g6_case",
                    "case_id": case_id,
                    "hit_count": result["hit_count"],
                    "elapsed_ms": result["elapsed_ms"],
                }
            ),
            flush=True,
        )
    probe = {
        "variant": "G6",
        "acceptance_grade": False,
        "indexing_elapsed_ms": round(index.elapsed_ms, 1),
        "indexed_file_count": index.file_count,
        "indexed_storage_bytes": index.storage_bytes,
        "cpu_seconds": round(_cpu_seconds() - cpu_before, 3),
        "max_rss_mb": _rss_mb(),
        "case_count": len(cases),
        "cases": cases,
        "generated_at": _now(),
        "note": "Deterministic extraction without Graphify. ERPNext and Frappe remain indexed.",
    }
    probe["scores"] = _score_variant(probe, labels, split)
    _write(OUT / "g6_probe.json", probe)
    _write(OUT / "g6_score.json", probe["scores"])
    return probe


def _load_yaml(path: Path) -> dict[str, Any]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _json_default(value: Any) -> str:
    """Serialize YAML dates and other non-JSON scalars without spec bodies."""
    iso = getattr(value, "isoformat", None)
    if callable(iso):
        return str(iso())
    return str(value)


def _yaml_to_json_bytes(path: Path) -> bytes:
    return json.dumps(
        _load_yaml(path), separators=(",", ":"), default=_json_default
    ).encode("utf-8")


def _engine_findings(stdout: str) -> list[dict[str, Any]]:
    try:
        payload = json.loads(stdout or "[]")
    except json.JSONDecodeError:
        return []
    if isinstance(payload, dict):
        payload = payload.get("changes") or payload.get("breaking") or []
    if not isinstance(payload, list):
        return []
    rows = []
    for item in payload:
        if isinstance(item, dict):
            rows.append({"id": str(item.get("id") or ""), "level": item.get("level")})
    return rows


def _prf_breaking(rows: list[dict[str, Any]], predicted_key: str = "predicted_breaking") -> dict[str, Any]:
    tp = fp = fn = tn = unknown = 0
    for row in rows:
        expected = row.get("expected_breaking")
        predicted = row.get(predicted_key)
        if predicted is None:
            unknown += 1
            continue
        if expected is True and predicted is True:
            tp += 1
        elif expected is False and predicted is True:
            fp += 1
        elif expected is True and predicted is False:
            fn += 1
        elif expected is False and predicted is False:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = None
    if precision is not None and recall is not None and precision + recall:
        f1 = 2 * precision * recall / (precision + recall)
    classified = tp + fp + fn + tn
    return {
        "true_positive": tp,
        "false_positive": fp,
        "false_negative": fn,
        "true_negative": tn,
        "unknown": unknown,
        "unknown_rate": None if not rows else round(unknown / len(rows), 4),
        "accuracy": None if classified == 0 else round((tp + tn) / classified, 4),
        "precision": None if precision is None else round(precision, 4),
        "recall": None if recall is None else round(recall, 4),
        "f1": None if f1 is None else round(f1, 4),
    }


def _predicted_from_class(classification: str | None) -> bool | None:
    if classification == "breaking":
        return True
    if classification == "non_breaking":
        return False
    return None


def _run_engine(runner: OfflineOasdiffRunner, baseline: bytes, candidate: bytes) -> dict[str, Any]:
    started = time.perf_counter()
    engine = runner.run_changelog(baseline=baseline, candidate=candidate, timeout_seconds=20.0)
    findings = _engine_findings(engine.stdout)
    mapped = classify_oasdiff_result(
        exit_code=engine.exit_code,
        stdout=engine.stdout,
        stderr=engine.stderr,
        timed_out=engine.timed_out,
        truncated=engine.truncated,
        transient=False,
        baseline_fingerprint="baseline",
        candidate_fingerprint="candidate",
        opaque_mismatch=None,
    )
    classification = None
    if mapped.durable and mapped.evidence is not None:
        classification = str(mapped.evidence.classification.value)
    return {
        "ok": engine.exit_code in {0, 1} and not engine.timed_out,
        "exit_code": engine.exit_code,
        "timed_out": engine.timed_out,
        "finding_count": len(findings),
        "change_ids": [item["id"] for item in findings],
        "engine_severities": [item.get("level") for item in findings],
        "findings": findings,
        "adr0021_classification": classification,
        "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 1),
        "raw_detection": bool(findings),
    }


def _product_compare(
    ingest_fn: Any,
    compare_fn: Any,
    *,
    pair_id: str,
    baseline_bytes: bytes,
    candidate_bytes: bytes,
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        baseline_rev = ingest_fn(
            document_bytes=baseline_bytes,
            contract_id=pair_id,
            source_id=f"{pair_id}-baseline",
        )
        candidate_rev = ingest_fn(
            document_bytes=candidate_bytes,
            contract_id=pair_id,
            source_id=f"{pair_id}-candidate",
        )
        compared = compare_fn(
            contract_id=pair_id,
            baseline_revision_id=baseline_rev["revision_id"],
            candidate_revision_id=candidate_rev["revision_id"],
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "ingest_ok": False,
            "classification": None,
            "predicted_breaking": None,
            "reason": f"{type(exc).__name__}",
            "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 1),
        }
    classification = compared.get("classification")
    return {
        "ok": True,
        "ingest_ok": True,
        "availability": compared.get("availability"),
        "finding_count": compared.get("finding_count"),
        "change_ids": compared.get("change_ids"),
        "classification": classification,
        "predicted_breaking": _predicted_from_class(
            None if classification is None else str(classification)
        ),
        "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 1),
    }


def _swagger2_diagnostic() -> dict[str, Any]:
    baseline = {
        "swagger": "2.0",
        "info": {"title": "demo", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "parameters": [{"name": "q", "in": "query", "required": False, "type": "string"}],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
        "definitions": {"Item": {"type": "object", "properties": {"id": {"type": "string"}}}},
    }
    removed = {
        "swagger": "2.0",
        "info": {"title": "demo", "version": "1"},
        "paths": {"/items": {"get": {"responses": {"200": {"description": "ok"}}}}},
        "definitions": {"Item": {"type": "object", "properties": {"id": {"type": "string"}}}},
    }
    structural = compare_openapi(baseline, removed)
    classified = classify_change_ids(structural["change_ids"])
    return {
        "openapi_or_swagger": "2.0",
        "change_ids": structural["change_ids"],
        "classification": classified["classification"],
        "expected_breaking": True,
        "note": "Synthetic Swagger 2.0 diagnostic; not a historical API pair.",
    }


def run_oasdiff_variants() -> dict[str, Any]:
    """Run O1–O5 on public pairs and re-execute controlled scenarios.

    Returns:
        dict[str, Any]: Variant results without private specification bodies.
    """
    require_oasdiff_runtime()
    manifest = json.loads((PUBLIC / "manifest.json").read_text(encoding="utf-8"))
    expected = {
        pair["pair_id"]: pair
        for pair in json.loads(PUBLIC_GROUND_TRUTH.read_text(encoding="utf-8")).get(
            "pairs"
        )
        or []
    }
    spec_rows = diagnose_specs()
    product_pairs = diagnose_pairs(spec_rows)
    runner = OfflineOasdiffRunner()
    ingest_fn, compare_fn = build_product_callables(project_id="eval-proj")
    o1_rows: list[dict[str, Any]] = []
    o2_rows: list[dict[str, Any]] = []
    o3_rows: list[dict[str, Any]] = []
    o4_rows: list[dict[str, Any]] = []
    product_by_id = {
        item.get("pair_id"): item for item in (product_pairs.get("pairs") or [])
    }
    for pair in manifest.get("pairs") or []:
        pair_id = pair["pair_id"]
        baseline_path = PUBLIC / pair["baseline_spec"]
        candidate_path = PUBLIC / pair["candidate_spec"]
        label = expected.get(pair_id) or {}
        structural = compare_openapi(_load_yaml(baseline_path), _load_yaml(candidate_path))
        o4_class = classify_change_ids(
            structural["change_ids"],
            docs_only=bool(structural.get("docs_only")),
            unchanged=bool(structural.get("unchanged")),
        )
        engine = _run_engine(
            runner, _yaml_to_json_bytes(baseline_path), _yaml_to_json_bytes(candidate_path)
        )
        o1_rows.append(
            {
                "pair_id": pair_id,
                "openapi": pair.get("openapi"),
                "ok": engine["ok"],
                "exit_code": engine["exit_code"],
                "finding_count": engine["finding_count"],
                "change_ids": engine["change_ids"],
                "engine_severities": engine["engine_severities"],
                "expected_breaking": label.get("expected_breaking"),
                "structural_change": label.get("structural_change"),
                "raw_detection": engine["raw_detection"],
                "predicted_breaking": True if engine["raw_detection"] else False,
                "elapsed_ms": engine["elapsed_ms"],
                "timed_out": engine["timed_out"],
            }
        )
        product = product_by_id.get(pair_id) or {}
        compare = product.get("compare") or {}
        classification = compare.get("classification")
        o2_rows.append(
            {
                "pair_id": pair_id,
                "ok": bool(product.get("ingest_ok")),
                "ingest_ok": bool(product.get("ingest_ok")),
                "blocked_reason": product.get("blocked_reason"),
                "classification": classification,
                "expected_breaking": label.get("expected_breaking"),
                "predicted_breaking": _predicted_from_class(
                    None if classification is None else str(classification)
                ),
                "finding_count": compare.get("finding_count"),
                "change_ids": compare.get("change_ids"),
            }
        )
        o3 = classify_engine_findings(
            engine["findings"],
            docs_only=bool(structural.get("docs_only")),
            unchanged=bool(structural.get("unchanged")),
        )
        o3_rows.append(
            {
                "pair_id": pair_id,
                "classification": o3["classification"],
                "expected_breaking": label.get("expected_breaking"),
                "predicted_breaking": _predicted_from_class(str(o3["classification"])),
                "raw_change_ids": engine["change_ids"],
                "policy_version": POLICY_VERSION,
                "engine_severities": o3.get("engine_severities"),
            }
        )
        o4_rows.append(
            {
                "pair_id": pair_id,
                "classification": o4_class["classification"],
                "change_ids": structural["change_ids"],
                "docs_only": structural["docs_only"],
                "expected_breaking": label.get("expected_breaking"),
                "predicted_breaking": _predicted_from_class(str(o4_class["classification"])),
            }
        )

    controlled = (
        json.loads(CONTROLLED_SUMMARY.read_text(encoding="utf-8"))
        if CONTROLLED_SUMMARY.is_file()
        else {}
    )
    historical_o2: list[dict[str, Any]] = []
    o1_controlled: list[dict[str, Any]] = []
    o2_controlled: list[dict[str, Any]] = []
    o3_controlled: list[dict[str, Any]] = []
    o4_controlled: list[dict[str, Any]] = []
    for scenario in controlled.get("scenarios") or []:
        if scenario.get("status") != "EXECUTED":
            continue
        historical_o2.append(
            {
                "scenario_id": scenario.get("scenario_id"),
                "classification": scenario.get("classification"),
                "expected_breaking": scenario.get("expected_breaking"),
                "predicted_breaking": _predicted_from_class(scenario.get("classification")),
                "change_ids": scenario.get("change_ids"),
            }
        )
        alias = scenario.get("alias")
        original = PRIVATE_RAW / ("AWX.yaml" if alias == "private_spec_a" else "ZABBIX.yaml")
        candidate = PRIVATE_CONTROLLED / f"{scenario.get('scenario_id')}.yaml"
        if not (original.is_file() and candidate.is_file()):
            continue
        structural = compare_openapi(_load_yaml(original), _load_yaml(candidate))
        engine = _run_engine(
            runner, _yaml_to_json_bytes(original), _yaml_to_json_bytes(candidate)
        )
        o1_controlled.append(
            {
                "scenario_id": scenario.get("scenario_id"),
                "ok": engine["ok"],
                "raw_detection": engine["raw_detection"],
                "change_ids": engine["change_ids"],
                "engine_severities": engine["engine_severities"],
                "expected_breaking": scenario.get("expected_breaking"),
                "predicted_breaking": True if engine["raw_detection"] else False,
                "elapsed_ms": engine["elapsed_ms"],
            }
        )
        product = _product_compare(
            ingest_fn,
            compare_fn,
            pair_id=str(scenario.get("scenario_id")),
            baseline_bytes=original.read_bytes(),
            candidate_bytes=candidate.read_bytes(),
        )
        o2_controlled.append(
            {
                "scenario_id": scenario.get("scenario_id"),
                **product,
                "expected_breaking": scenario.get("expected_breaking"),
            }
        )
        o3 = classify_engine_findings(
            engine["findings"],
            docs_only=bool(structural.get("docs_only")),
            unchanged=bool(structural.get("unchanged")),
        )
        o3_controlled.append(
            {
                "scenario_id": scenario.get("scenario_id"),
                "alias": alias,
                "category": scenario.get("category"),
                "historical_o2_classification": scenario.get("classification"),
                "o3_classification": o3["classification"],
                "expected_breaking": scenario.get("expected_breaking"),
                "change_ids": engine["change_ids"],
                "predicted_breaking": _predicted_from_class(str(o3["classification"])),
            }
        )
        o4 = classify_change_ids(
            structural["change_ids"],
            docs_only=bool(structural.get("docs_only")),
            unchanged=bool(structural.get("unchanged")),
        )
        o4_controlled.append(
            {
                "scenario_id": scenario.get("scenario_id"),
                "classification": o4["classification"],
                "change_ids": structural["change_ids"],
                "docs_only": structural["docs_only"],
                "expected_breaking": scenario.get("expected_breaking"),
                "predicted_breaking": _predicted_from_class(str(o4["classification"])),
            }
        )

    payload = {
        "generated_at": _now(),
        "acceptance_grade": False,
        "policy_version": POLICY_VERSION,
        "controlled_mutations_are_not_historical": True,
        "normalization": {
            "successful_product_normalizations": sum(1 for row in spec_rows if row["product_ok"]),
            "failed_product_normalizations": sum(1 for row in spec_rows if not row["product_ok"]),
            "kernector_defect_candidates": [
                row["spec"]
                for row in spec_rows
                if row["rejection_class"] == "kernector_defect_candidate"
            ],
            "independently_invalid": [
                row["spec"]
                for row in spec_rows
                if row["rejection_class"] == "correct_fail_closed_independently_invalid"
            ],
            "by_version": {},
            "specs": [
                {
                    "spec": row["spec"],
                    "openapi_or_swagger": row["openapi_or_swagger"],
                    "independent_valid": row["independent_valid"],
                    "product_ok": row["product_ok"],
                    "failure_code": row["failure_code"],
                    "rejection_class": row["rejection_class"],
                    "product_error": row["product_error"],
                    "independent_error": row["independent_error"],
                }
                for row in spec_rows
            ],
        },
        "swagger2_diagnostic": _swagger2_diagnostic(),
        "O1": {
            "pairs": o1_rows,
            "raw_detection_pairs": sum(1 for row in o1_rows if row.get("raw_detection")),
            "metrics_raw_detection_as_breaking_proxy": _prf_breaking(o1_rows),
            "controlled": o1_controlled,
            "controlled_metrics_raw_detection_as_breaking_proxy": _prf_breaking(o1_controlled),
        },
        "O2": {
            "public_pairs": o2_rows,
            "public_ingest_ok": sum(1 for row in o2_rows if row.get("ingest_ok")),
            "public_metrics": _prf_breaking(o2_rows),
            "controlled": o2_controlled,
            "controlled_ingest_ok": sum(1 for row in o2_controlled if row.get("ingest_ok")),
            "controlled_metrics": _prf_breaking(o2_controlled),
            "historical_t50u": historical_o2,
            "historical_metrics": _prf_breaking(historical_o2),
        },
        "O3": {
            "public_pairs": o3_rows,
            "public_metrics": _prf_breaking(o3_rows),
            "controlled": o3_controlled,
            "controlled_metrics": _prf_breaking(o3_controlled),
        },
        "O4": {
            "public_pairs": o4_rows,
            "public_metrics": _prf_breaking(o4_rows),
            "controlled": o4_controlled,
            "controlled_metrics": _prf_breaking(o4_controlled),
        },
        "O5": {
            "api_compatibility": "NOT_APPLICABLE",
            "reason": "Kernector RAG without oasdiff does not classify OpenAPI compatibility.",
            "downstream_source": "latest Config A exploratory run; LLM rerun blocked if OPENROUTER_API_KEY unset",
            "openrouter_present": bool((os.environ.get("OPENROUTER_API_KEY") or "").strip()),
        },
        "max_rss_mb": _rss_mb(),
        "cpu_seconds": _cpu_seconds(),
    }
    by_version: dict[str, dict[str, int]] = {}
    for row in spec_rows:
        version = str(row.get("openapi_or_swagger") or "unknown")
        bucket = by_version.setdefault(version, {"total": 0, "product_ok": 0, "independent_ok": 0})
        bucket["total"] += 1
        bucket["product_ok"] += int(bool(row.get("product_ok")))
        bucket["independent_ok"] += int(bool(row.get("independent_valid")))
    payload["normalization"]["by_version"] = by_version
    _write(OUT / "oasdiff_variants.json", payload)
    return payload


def summarize(split: dict[str, Any]) -> dict[str, Any]:
    """Write the t61u summary from completed variant artifacts.

    Args:
        split (dict[str, Any]): Frozen tuning/held-out split.

    Returns:
        dict[str, Any]: Summary payload.
    """
    variants = {}
    for name in ("g1", "g2", "g3", "g4", "g5", "g6"):
        path = OUT / f"{name}_score.json"
        if path.is_file():
            variants[name.upper()] = json.loads(path.read_text(encoding="utf-8"))
    oasdiff = {}
    o_path = OUT / "oasdiff_variants.json"
    if o_path.is_file():
        oasdiff = json.loads(o_path.read_text(encoding="utf-8"))
    best = None
    best_f1 = -1.0
    for name, score in variants.items():
        if name == "G2":
            continue
        f1 = (score.get("held_out_retrieval") or {}).get("f1")
        if isinstance(f1, (int, float)) and f1 > best_f1:
            best_f1 = float(f1)
            best = name
    payload = {
        "generated_at": _now(),
        "acceptance_grade": False,
        "acceptance_status": "INCONCLUSIVE",
        "split": split,
        "graphify_variants": {
            name: {
                "retrieval": score.get("retrieval"),
                "selected": score.get("selected"),
                "held_out_retrieval": score.get("held_out_retrieval"),
                "held_out_selected": score.get("held_out_selected"),
                "relationships": score.get("relationships"),
                "mean_selected_file_count": score.get("mean_selected_file_count"),
                "mean_files_discarded_by_selection": score.get("mean_files_discarded_by_selection"),
            }
            for name, score in variants.items()
        },
        "best_graphify_variant_excluding_g2_diagnostic": best,
        "oasdiff": {
            "O1_public_raw_metrics": (oasdiff.get("O1") or {}).get(
                "metrics_raw_detection_as_breaking_proxy"
            ),
            "O2_public_ingest_ok": (oasdiff.get("O2") or {}).get("public_ingest_ok"),
            "O2_public_metrics": (oasdiff.get("O2") or {}).get("public_metrics"),
            "O2_controlled_metrics": (oasdiff.get("O2") or {}).get("controlled_metrics"),
            "O3_public_metrics": (oasdiff.get("O3") or {}).get("public_metrics"),
            "O3_controlled_metrics": (oasdiff.get("O3") or {}).get("controlled_metrics"),
            "O4_public_metrics": (oasdiff.get("O4") or {}).get("public_metrics"),
            "O4_controlled_metrics": (oasdiff.get("O4") or {}).get("controlled_metrics"),
            "O5": oasdiff.get("O5"),
            "normalization": {
                key: (oasdiff.get("normalization") or {}).get(key)
                for key in (
                    "successful_product_normalizations",
                    "failed_product_normalizations",
                    "kernector_defect_candidates",
                    "independently_invalid",
                    "by_version",
                )
            },
        },
        "llm_rerun": {
            "openrouter_present": bool((os.environ.get("OPENROUTER_API_KEY") or "").strip()),
            "status": "blocked_missing_credentials"
            if not (os.environ.get("OPENROUTER_API_KEY") or "").strip()
            else "credentials_present",
        },
    }
    _write(OUT / "summary.json", payload)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Run #733 t61u evaluation experiments")
    parser.add_argument(
        "--stage",
        choices=("split", "g6", "oasdiff", "graphify", "summary", "all"),
        default="all",
    )
    parser.add_argument("--variant", default="G1")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    split_path = OUT / "split.json"
    split = json.loads(split_path.read_text(encoding="utf-8")) if split_path.is_file() else freeze_split()
    if args.stage in {"split", "all"}:
        split = freeze_split()
    if args.stage in {"g6", "all"}:
        run_g6(split)
    if args.stage in {"oasdiff", "all"}:
        run_oasdiff_variants()
    if args.stage == "graphify":
        run_graphify_variant(args.variant, split)
    if args.stage == "all":
        for variant in ("G2", "G1", "G4", "G3", "G5"):
            run_graphify_variant(variant, split)
    if args.stage in {"summary", "all"}:
        print(json.dumps(summarize(split), indent=2))
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "generate_733_report.py")],
            cwd=str(REPO),
            check=False,
        )
        if proc.returncode != 0:
            print(
                "generate_733_report failed after t61u summary; "
                "benchmark execution is not complete",
                file=sys.stderr,
            )
            return proc.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
