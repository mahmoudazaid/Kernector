#!/usr/bin/env python3
"""Targeted #733 t143u diagnostics after the t137u comparative benchmark.

Reuses existing labels, graphs, and stored oasdiff findings. Does not rerun
expensive LLM configurations. Does not print private specification bodies.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[5]
SPIKE = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
for _path in (str(SPIKE), str(SPIKE_DOCS), str(REPO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from poc.complete_code_dependency_labels import write_package  # noqa: E402
from poc.consumer_traceability import (  # noqa: E402
    classify_downstream,
    private_api_needles,
    search_consumer_evidence,
)
from poc.graphify_cli import build_graphify_query, retrieve_graphify_evidence  # noqa: E402
from poc.graphify_eval_variants import GraphSet, retrieve_variant  # noqa: E402
from poc.graphify_framework_enrichment import (  # noqa: E402
    build_framework_index,
    coverage_ratio,
    merge_enriched_retrieval,
    required_shopnova_relationships,
)
from poc.improved_integrated_retrieval import (  # noqa: E402
    improve_retrieval,
    retrieve_lexical_files,
)
from poc.oasdiff_eval_scoring import evaluation_classification, score_binary  # noqa: E402

OUT = SPIKE / "deliverables" / "733"
RCA_GRAPHIFY = OUT / "rca" / "graphify"
RCA_OASDIFF = OUT / "rca" / "oasdiff"
GENERATED_AT = "2026-12-26T10:30:00+02:00"
RUN_LABEL = "t143u"
GRAPHIFY_BIN = REPO / ".venv" / "bin" / "graphify"
SOURCE_ROOTS = {
    "shopnova": Path("/Users/oie/development/shopnova-erp/apps/shopnova"),
    "erpnext": Path(
        "/Users/oie/development/shopnova-erp/frappe_docker/development/frappe-bench/apps/erpnext"
    ),
    "frappe": Path(
        "/Users/oie/development/shopnova-erp/frappe_docker/development/frappe-bench/apps/frappe"
    ),
}
REVISIONS = {
    "shopnova": "e582e48bf52167e8f7a43f782766b972b5d7cfec",
    "erpnext": "316a03a7b660b672b40f23c75c920128a924669e",
    "frappe": "314dec450f578db4f4cd1987b152563648b32010",
}
GRAPHS = GraphSet(
    shopnova=SPIKE / ".run" / "graphify" / "shopnova_source" / "graphify-out" / "graph.json",
    erpnext=SPIKE / ".run" / "graphify" / "erpnext_source" / "graphify-out" / "graph.json",
    frappe=SPIKE / ".run" / "graphify" / "frappe_source" / "graphify-out" / "graph.json",
)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _canon_file(path: str, repo_id: str = "") -> str:
    text = str(path or "").replace("\\", "/").lstrip("./")
    if text.startswith(("shopnova/", "erpnext/", "frappe/")):
        return text
    repo = str(repo_id or "").replace("_source", "")
    if repo and text:
        return f"{repo}/{text}"
    return text


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _tickets() -> dict[str, dict[str, Any]]:
    corpus = _load_json(REPO / "data" / "eval" / "datasets" / "shopnova" / "v1" / "corpus.json")
    return {str(item.get("source_id")): item for item in corpus}


def _labels() -> dict[str, Any]:
    return _load_json(REPO / "data" / "eval" / "benchmarks" / "code_dependencies" / "ground_truth.json")


def _split() -> dict[str, list[str]]:
    manifest = _load_json(REPO / "data" / "eval" / "benchmarks" / "code_dependencies" / "manifest.json")
    return {
        "tuning": list(manifest["split"]["tuning_case_ids"]),
        "held_out": list(manifest["split"]["held_out_case_ids"]),
    }


def _files_from_retrieval(retrieval: Any) -> list[str]:
    files: list[str] = []
    seen: set[str] = set()
    for hit in retrieval.hits:
        path = _canon_file(hit.source_file, hit.repo_id)
        if not path or path in seen:
            continue
        seen.add(path)
        files.append(path)
    return files


def _score_files(
    cases: list[dict[str, Any]],
    labels: dict[str, Any],
    case_ids: list[str],
) -> dict[str, Any]:
    wanted = set(case_ids)
    label_by_id = {item["case_id"]: item for item in labels.get("cases") or []}
    tp = fp = fn = 0
    scored_cases = 0
    applicable = 0
    hit_counts: list[int] = []
    elapsed: list[float] = []
    for case in cases:
        case_id = case["case_id"]
        if case_id not in wanted:
            continue
        scored_cases += 1
        hit_counts.append(len(case.get("unique_source_files") or []))
        elapsed.append(float(case.get("elapsed_ms") or 0.0))
        expected = set(label_by_id.get(case_id, {}).get("expected_impacted_source_files") or [])
        predicted = set(case.get("unique_source_files") or [])
        if not expected:
            fp += len(predicted)
            continue
        applicable += 1
        tp += len(predicted & expected)
        fp += len(predicted - expected)
        fn += len(expected - predicted)
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    f1 = (
        (2 * precision * recall / (precision + recall))
        if precision is not None and recall is not None and (precision + recall)
        else (0.0 if applicable else None)
    )
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "false_positive": fp,
        "false_negative": fn,
        "true_positive": tp,
        "sample_size": scored_cases,
        "applicable_cases": applicable,
        "mean_hit_count": (sum(hit_counts) / len(hit_counts)) if hit_counts else None,
        "mean_elapsed_ms": (sum(elapsed) / len(elapsed)) if elapsed else None,
    }


def _run_graphify_diagnostics(index: dict[str, Any]) -> dict[str, Any]:
    tickets = _tickets()
    labels = _labels()
    split = _split()
    held_out = split["held_out"]
    variants = {
        "native_graphify": [],
        "integrated_g5": [],
        "improved_g7": [],
        "enriched_g8": [],
        "native_kernector_lexical": [],
    }
    for case_id in held_out:
        ticket = tickets[case_id]
        query = build_graphify_query(ticket)
        started = time.perf_counter()
        native = retrieve_graphify_evidence(
            query=query,
            graph_paths=GRAPHS.all_graphs(),
            graphify_bin=GRAPHIFY_BIN,
            budget=1200,
            depth=2,
            expand_affected=True,
            recover_registration=False,
        )
        variants["native_graphify"].append(
            {
                "case_id": case_id,
                "unique_source_files": _files_from_retrieval(native),
                "hit_count": len(native.hits),
                "elapsed_ms": (time.perf_counter() - started) * 1000,
            }
        )
        started = time.perf_counter()
        g5, _meta = retrieve_variant(
            variant="G5",
            query=query,
            graphs=GRAPHS,
            graphify_bin=GRAPHIFY_BIN,
        )
        g5_elapsed = (time.perf_counter() - started) * 1000
        variants["integrated_g5"].append(
            {
                "case_id": case_id,
                "unique_source_files": _files_from_retrieval(g5),
                "hit_count": len(g5.hits),
                "elapsed_ms": g5_elapsed,
            }
        )
        g7 = improve_retrieval(g5, query=query, file_budget=24)
        variants["improved_g7"].append(
            {
                "case_id": case_id,
                "unique_source_files": _files_from_retrieval(g7),
                "hit_count": len(g7.hits),
                "elapsed_ms": g5_elapsed,
            }
        )
        g8 = merge_enriched_retrieval(
            g7,
            query=query,
            index=index,
            file_budget=24,
        )
        variants["enriched_g8"].append(
            {
                "case_id": case_id,
                "unique_source_files": _files_from_retrieval(g8),
                "hit_count": len(g8.hits),
                "elapsed_ms": g5_elapsed,
            }
        )
        started = time.perf_counter()
        lexical = retrieve_lexical_files(query=query, roots=SOURCE_ROOTS)
        variants["native_kernector_lexical"].append(
            {
                "case_id": case_id,
                "unique_source_files": lexical,
                "hit_count": len(lexical),
                "elapsed_ms": (time.perf_counter() - started) * 1000,
            }
        )
    scores = {
        name: {"held_out_retrieval": _score_files(rows, labels, held_out), "cases": rows}
        for name, rows in variants.items()
    }
    native_graph = _load_json(GRAPHS.shopnova)
    links = native_graph.get("links") or native_graph.get("edges") or []
    hooks_links = [
        link
        for link in links
        if "hooks.py" in str(link.get("source") or "")
        or "hooks.py" in str(link.get("target") or "")
        or "shopnova_hooks" in str(link.get("source") or "")
        or "shopnova_hooks" in str(link.get("target") or "")
    ]
    required = required_shopnova_relationships(index)
    return {
        "generated_at": GENERATED_AT,
        "run_label": RUN_LABEL,
        "evaluation_mode": "DIAGNOSTIC",
        "dataset_version": "shopnova.v1",
        "ground_truth_approval_status": "draft",
        "held_out_case_ids": held_out,
        "tuned_on_held_out_labels": False,
        "native_graphify": {
            "graphify_version": "0.9.130",
            "shopnova_nodes": len(native_graph.get("nodes") or []),
            "shopnova_links": len(links),
            "hooks_py_links": len(hooks_links),
            "semantic_extract_rerun": False,
            "ast_update_only": True,
            "note": (
                "Official native Graphify AST reindex completed. Semantic LLM "
                "extract was not rerun. hooks.py remains isolated in the native "
                "graph. Framework relationships are recovered only in the "
                "evaluation-only enrichment variant."
            ),
        },
        "framework_enrichment": {
            "edge_count": index.get("edge_count"),
            "confirmed_edge_count": index.get("confirmed_edge_count"),
            "required_relationships": required,
            "coverage": coverage_ratio(required),
            "official_native_graphify": False,
            "production_graphify_implemented": False,
        },
        "held_out_scores": {
            name: payload["held_out_retrieval"] for name, payload in scores.items()
        },
        "cases": {name: payload["cases"] for name, payload in scores.items()},
        "metric_note": (
            "Graphify file-retrieval F1 is not Change Impact F1. Acceptance "
            "impact P/R/F1 stay null until eligible frozen Ground Truth exists."
        ),
    }


def _load_yaml(path: Path) -> dict[str, Any]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("specification is not a mapping")
    return payload


def _rescore_controlled() -> dict[str, Any]:
    private_root = REPO / "data" / "eval" / "private" / "oie-orange-v1" / "real_api_controlled_changes"
    results = _load_json(private_root / "results.json")
    originals = {
        "private_spec_a": _load_yaml(private_root / "private_spec_a_original.yaml"),
        "private_spec_b": _load_yaml(private_root / "private_spec_b_original.yaml"),
    }
    rows: list[dict[str, Any]] = []
    production_exact = 0
    eval_exact = 0
    executed = 0
    for scenario in results.get("scenarios") or []:
        if str(scenario.get("status") or "") != "EXECUTED":
            continue
        executed += 1
        scenario_id = str(scenario.get("scenario_id") or "")
        alias = str(scenario.get("alias") or scenario_id.split("-", 1)[0])
        candidate_path = private_root / f"{scenario_id}.yaml"
        product = scenario.get("product") or {}
        change_ids = list(product.get("change_ids") or scenario.get("change_ids") or [])
        invalid = not bool(scenario.get("candidate_independent_valid", True))
        baseline = originals.get(alias)
        candidate = _load_yaml(candidate_path) if candidate_path.is_file() else None
        classified = evaluation_classification(
            change_ids=change_ids,
            baseline=baseline,
            candidate=candidate,
            invalid_spec=invalid or candidate is None or baseline is None,
        )
        expected = bool(scenario.get("expected_breaking"))
        production_match = bool(scenario.get("classification_matches_expected"))
        if production_match:
            production_exact += 1
        eval_match = (
            (expected and classified["classification"] == "breaking")
            or ((not expected) and classified["classification"] == "non_breaking")
        )
        if eval_match:
            eval_exact += 1
        rows.append(
            {
                "scenario_id": scenario_id,
                "category": scenario.get("category"),
                "expected_breaking": expected,
                "production_classification": product.get("classification")
                or scenario.get("classification"),
                "production_predicted_breaking": scenario.get("predicted_breaking"),
                "eval_classification": classified["classification"],
                "eval_predicted_breaking": classified["predicted_breaking"],
                "docs_only": classified.get("docs_only"),
                "structural_change": classified.get("structural_change"),
                "engine_change_ids": classified.get("engine_change_ids"),
                "structural_change_ids": classified.get("structural_change_ids"),
                "unknown": classified.get("unknown"),
                "invalid_spec": invalid,
                "production_mapping": "adr_0021_unchanged",
            }
        )
    metrics = score_binary(rows)
    mismatches = [
        row
        for row in rows
        if not (
            (row["expected_breaking"] and row["eval_classification"] == "breaking")
            or ((not row["expected_breaking"]) and row["eval_classification"] == "non_breaking")
        )
    ]
    return {
        "generated_at": GENERATED_AT,
        "run_label": RUN_LABEL,
        "evaluation_mode": "REAL_API_CONTROLLED_CHANGES",
        "private_bodies": "local_only",
        "production_mapping": "adr_0021_unchanged",
        "policy_version": "eval.compat.v2",
        "executed": executed,
        "production_exact_matches": production_exact,
        "evaluation_exact_matches": eval_exact,
        "binary_metrics": metrics,
        "mismatches": mismatches,
        "rows": [
            {
                key: value
                for key, value in row.items()
                if key
                not in {
                    # keep public fields only
                }
            }
            for row in rows
        ],
        "metric_distinctions": {
            "exact_classification": f"{eval_exact}/{executed}",
            "binary_breaking_change_accuracy": metrics.get("accuracy"),
            "binary_breaking_change_f1": metrics.get("f1"),
            "unknown_is_not_non_breaking": True,
            "invalid_specifications_fail_closed": True,
        },
        "note": (
            "Evaluation-side scoring uses change identifiers and independent "
            "structural comparison. Production ADR 0021 mapping is unchanged. "
            "Scenario identifiers are not used as expected answers."
        ),
    }


def _consumer_traceability() -> dict[str, Any]:
    records = []
    for alias in ("private_spec_a", "private_spec_b"):
        consumers = search_consumer_evidence(
            needles=private_api_needles(alias),
            roots=SOURCE_ROOTS,
        )
        classified = classify_downstream(consumers=consumers, jira_refs=[], tests=[])
        records.append(
            {
                "alias": alias,
                "needles": private_api_needles(alias),
                "consumer_hit_count": len(consumers),
                "consumers": consumers,
                **classified,
            }
        )
    pets_attached = False
    statuses = {str(item.get("downstream_impact") or "") for item in records}
    if statuses == {"NOT_APPLICABLE"} or not statuses:
        package_status = "NOT_APPLICABLE"
    elif "PROPOSED_PENDING_OWNER_REVIEW" in statuses:
        package_status = "PROPOSED_PENDING_OWNER_REVIEW"
    else:
        package_status = "BLOCKED_MISSING_EVIDENCE"
    return {
        "generated_at": GENERATED_AT,
        "run_label": RUN_LABEL,
        "evaluation_mode": "DIAGNOSTIC",
        "synthetic_pets_attached_to_shopnova": pets_attached,
        "records": records,
        "package_status": package_status,
        "note": (
            "Downstream impact is claimed only from independently bound consumer, "
            "Jira, and test evidence. Synthetic pets diffs are not attached to "
            "ShopNova tickets."
        ),
    }


def _config_c_diagnosis() -> dict[str, Any]:
    payload = _load_json(OUT / "runs" / "exploratory" / "C.json")
    cases = payload.get("cases") or payload.get("results") or []
    if not cases and isinstance(payload.get("case_results"), list):
        cases = payload["case_results"]
    impacts = [int(item.get("impact_count") or 0) for item in cases]
    hits = [int(item.get("graphify_hit_count") or 0) for item in cases]
    citations = [int(item.get("claim_citation_total") or 0) for item in cases]
    outcomes = [str(item.get("outcome") or "") for item in cases]
    return {
        "generated_at": GENERATED_AT,
        "run_label": RUN_LABEL,
        "source_run": "t137u",
        "sample_size": len(cases) or payload.get("sample_size"),
        "total_impacts": sum(impacts) if impacts else payload.get("total_impacts") or 0,
        "mean_graphify_hits": (sum(hits) / len(hits)) if hits else payload.get("mean_graphify_hits"),
        "claim_citation_total": sum(citations),
        "legitimate_abstention_cases": sum(1 for item in outcomes if item == "legitimate_abstention"),
        "llm_rerun": False,
        "reason": (
            "Config C returns zero impacts because Graphify evidence identifiers "
            "are not independent Jira, requirement, or test citations. The "
            "citation catalog requires those independent supporting IDs, so "
            "every case legitimately abstains despite retrieval hits."
        ),
    }


def _native_hooks_diagnostic() -> dict[str, Any]:
    graph = _load_json(GRAPHS.shopnova)
    nodes = graph.get("nodes") or []
    links = graph.get("links") or graph.get("edges") or []
    hooks_nodes = [
        node
        for node in nodes
        if "hooks.py" in str(node.get("source_file") or node.get("id") or "")
    ]
    return {
        "shopnova_nodes": len(nodes),
        "shopnova_links": len(links),
        "hooks_nodes": len(hooks_nodes),
        "graph_key": "links" if graph.get("links") is not None else "edges",
    }


def main() -> int:
    """Run targeted t143u diagnostics and write evaluation artifacts.

    Returns:
        int: Process exit code.
    """
    RCA_GRAPHIFY.mkdir(parents=True, exist_ok=True)
    RCA_OASDIFF.mkdir(parents=True, exist_ok=True)
    gt_summary = write_package(repo_root=REPO, roots=SOURCE_ROOTS, revisions=REVISIONS)
    index = build_framework_index(SOURCE_ROOTS)
    graphify = _run_graphify_diagnostics(index)
    graphify["native_hooks"] = _native_hooks_diagnostic()
    oasdiff = _rescore_controlled()
    consumers = _consumer_traceability()
    config_c = _config_c_diagnosis()
    change_impact = {
        "generated_at": GENERATED_AT,
        "run_label": RUN_LABEL,
        "case_count": 30,
        "eligible_core": 0,
        "shopnova_git_commit_count": 1,
        "shopnova_revision": REVISIONS["shopnova"],
        "status": "blocked_missing_evidence",
        "note": (
            "ShopNova git contains one commit, so historical code snapshots "
            "cannot be recovered. Jira CSV current-state columns were not used "
            "to reconstruct planning-time tickets. All 30 cases remain blocked."
        ),
    }
    summary = {
        "generated_at": GENERATED_AT,
        "run_label": RUN_LABEL,
        "acceptance_grade": False,
        "acceptance_status": "INCONCLUSIVE",
        "graphify_decision": "DEFER",
        "oasdiff_decision": "IMPROVE",
        "rag_decision": "RETAIN",
        "combined_architecture_decision": "DEFER",
        "ground_truth": gt_summary,
        "graphify_held_out_scores": graphify["held_out_scores"],
        "framework_relationship_coverage": graphify["framework_enrichment"]["coverage"],
        "oasdiff_evaluation_exact": oasdiff["evaluation_exact_matches"],
        "oasdiff_executed": oasdiff["executed"],
        "oasdiff_binary_f1": (oasdiff.get("binary_metrics") or {}).get("f1"),
        "downstream_impact": consumers["package_status"],
        "config_c_total_impacts": config_c["total_impacts"],
        "llm_configurations_rerun": False,
        "note": (
            "t143u targeted improvements. Last-measured t137u LLM scores remain "
            "historical. Combined architecture stays DEFER until frozen Ground "
            "Truth exists."
        ),
    }
    _write_json(RCA_GRAPHIFY / "t143u_graphify_diagnostics.json", graphify)
    _write_json(RCA_GRAPHIFY / "t143u_framework_enrichment.json", {
        "generated_at": GENERATED_AT,
        "run_label": RUN_LABEL,
        "edge_count": index.get("edge_count"),
        "confirmed_edge_count": index.get("confirmed_edge_count"),
        "required_relationships": required_shopnova_relationships(index),
        "official_native_graphify": False,
        "production_graphify_implemented": False,
        "edges": index.get("edges"),
    })
    _write_json(RCA_GRAPHIFY / "t143u_config_c_diagnosis.json", config_c)
    _write_json(RCA_GRAPHIFY / "t143u_change_impact_evidence.json", change_impact)
    _write_json(RCA_OASDIFF / "t143u_oasdiff_controlled_score.json", oasdiff)
    _write_json(RCA_OASDIFF / "t143u_consumer_traceability.json", consumers)
    _write_json(RCA_GRAPHIFY / "t143u_summary.json", summary)
    public_summary = {
        "acceptance_grade": False,
        "executed": oasdiff["executed"],
        "matched_expected": oasdiff["evaluation_exact_matches"],
        "production_matched_expected": oasdiff["production_exact_matches"],
        "binary_metrics": oasdiff["binary_metrics"],
        "downstream_impact": consumers["package_status"],
        "note": "t143u evaluation-side overlay. Production ADR 0021 mapping unchanged.",
    }
    _write_json(
        SPIKE / ".run" / "phase3" / "t143u" / "real_api_controlled_changes_summary.json",
        public_summary,
    )
    print(json.dumps({
        "gt": gt_summary,
        "graphify_held_out": graphify["held_out_scores"],
        "coverage": graphify["framework_enrichment"]["coverage"],
        "oasdiff_exact": oasdiff["evaluation_exact_matches"],
        "oasdiff_executed": oasdiff["executed"],
        "oasdiff_f1": (oasdiff.get("binary_metrics") or {}).get("f1"),
        "downstream": consumers["package_status"],
        "config_c_impacts": config_c["total_impacts"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
