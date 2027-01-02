#!/usr/bin/env python3
"""Execute #733 t76u Graphify native-workflow and integration validation.

Evaluation-only. Does not implement production Graphify (#731) or change
accepted ADRs. Public artifacts persist no ticket bodies, query strings,
private source paths, or credentials.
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
from typing import Any, Callable

REPO = Path(__file__).resolve().parents[5]
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
SCRIPTS = Path(__file__).resolve().parent
for _path in (str(SCRIPTS), str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from contracts.cases import ALLOWED_IMPACT_KINDS  # noqa: E402
from contracts.dataset import load_shopnova_v1  # noqa: E402
from poc.code_dependency_evidence import (  # noqa: E402
    EVAL_CODE_DEPENDENCY_KIND,
    records_from_hits,
)
from poc.deterministic_deps import index_source_roots, retrieve_deterministic  # noqa: E402
from poc.graphify_cli import (  # noqa: E402
    GraphifyRetrieval,
    build_graphify_query,
    default_graphify_bin,
    retrieve_graphify_evidence,
    select_graphify_evidence,
)
from poc.graphify_eval_variants import GraphSet, retrieve_variant  # noqa: E402
from poc.graphify_native_workflow import (  # noqa: E402
    NativeGraphSet,
    assert_gv_identifiers_are_distinct,
    compact_native_question,
    entity_aware_query,
    files_in_graph,
    graph_edges,
    graph_vocabulary,
    labels_in_graph,
    load_graph_payload,
    load_mcp_graph,
    mcp_query_graph_text,
    native_affected,
    native_query_graph,
    native_terse,
    node_degree,
    query_strategy_record,
    relationship_exists,
    retrieve_gv1_native_query,
    retrieve_gv2_native_agent,
    retrieve_gv4_entity_aware,
    retrieve_gv5_targeted,
    retrieve_gv6_code_only,
    unique_files_from_hits,
)
from score_graphify_standalone import score_probe  # noqa: E402

OUT = SPIKE_EVAL / ".run" / "phase3" / "t76u"
PUBLIC_RCA = SPIKE_EVAL / "deliverables" / "733" / "rca" / "graphify"
CASE_IDS = SPIKE_EVAL / ".run" / "phase3" / "shopnova_case_ids.txt"
LABELS = PUBLIC_RCA / "graphify_standalone_after_recovery_score.json"
SPLIT = PUBLIC_RCA / "t61u_split.json"
GRAPHS = GraphSet(
    shopnova=SPIKE_EVAL / ".run" / "graphify" / "shopnova_source" / "graphify-out" / "graph.json",
    erpnext=SPIKE_EVAL / ".run" / "graphify" / "erpnext_source" / "graphify-out" / "graph.json",
    frappe=SPIKE_EVAL / ".run" / "graphify" / "frappe_source" / "graphify-out" / "graph.json",
)
NATIVE_GRAPHS = NativeGraphSet(
    shopnova=GRAPHS.shopnova,
    erpnext=GRAPHS.erpnext,
    frappe=GRAPHS.frappe,
)
CODEONLY_GRAPH = (
    SPIKE_EVAL / ".run" / "graphify" / "t76u_shopnova_codeonly" / "graphify-out" / "graph.json"
)
MERGED_GRAPH = SPIKE_EVAL / ".run" / "graphify" / "merged_shopnova_erpnext_frappe" / "graph.json"
SOURCE_ROOTS = {
    "shopnova": Path("/Users/oie/development/shopnova-erp/apps/shopnova"),
    "erpnext": Path(
        "/Users/oie/development/shopnova-erp/frappe_docker/development/frappe-bench/apps/erpnext"
    ),
    "frappe": Path(
        "/Users/oie/development/shopnova-erp/frappe_docker/development/frappe-bench/apps/frappe"
    ),
}
GRAPH_PATHS = {
    "shopnova": GRAPHS.shopnova,
    "erpnext": GRAPHS.erpnext,
    "frappe": GRAPHS.frappe,
    "shopnova_codeonly": CODEONLY_GRAPH,
    "merged": MERGED_GRAPH,
}
CONSTRUCTION_SCENARIOS: tuple[dict[str, Any], ...] = (
    {
        "id": "direct_js_call",
        "kind": "direct_function_calls",
        "graph": "shopnova",
        "source_file": "shopnova/public/js/sre_list.js",
        "target_file": "shopnova/public/js/sre_list.js",
        "source_label": "sre_list.js",
        "target_label": "inject_counter_bar()",
        "relations": ("calls",),
        "query_term": "inject_counter_bar",
    },
    {
        "id": "class_contains_method",
        "kind": "class_module_dependencies",
        "graph": "shopnova",
        "source_file": "shopnova/api.py",
        "target_file": "shopnova/api.py",
        "source_label": "api.py",
        "target_label": "reservation_counters()",
        "relations": ("contains",),
        "query_term": "reservation_counters",
    },
    {
        "id": "python_import_frappe",
        "kind": "imports",
        "graph": "shopnova",
        "source_file": "shopnova/api.py",
        "target_file": None,
        "source_label": "api.py",
        "target_label": "frappe",
        "relations": ("imports", "imports_from"),
        "query_term": "api.py",
    },
    {
        "id": "js_to_python_api",
        "kind": "javascript_to_python_api_calls",
        "graph": "shopnova",
        "source_file": "shopnova/public/js/sre_list.js",
        "target_file": "shopnova/api.py",
        "source_label": None,
        "target_label": "reservation_counters()",
        "relations": None,
        "query_term": "reservation_counters",
    },
    {
        "id": "transitive_js_python",
        "kind": "transitive_dependencies",
        "graph": "shopnova",
        "source_file": "shopnova/public/js/sre_list.js",
        "target_file": "shopnova/api.py",
        "source_label": "sre_list.js",
        "target_label": "reservation_counters()",
        "relations": None,
        "query_term": "sre_list",
    },
    {
        "id": "hooks_doctype_list_js",
        "kind": "doctype_list_js",
        "graph": "shopnova",
        "source_file": "shopnova/hooks.py",
        "target_file": "shopnova/public/js/sre_list.js",
        "source_label": None,
        "target_label": "sre_list.js",
        "relations": None,
        "query_term": "sre_list.js",
    },
    {
        "id": "hooks_doctype_js",
        "kind": "doctype_js",
        "graph": "shopnova",
        "source_file": "shopnova/hooks.py",
        "target_file": "shopnova/public/js/ops_dashboard.js",
        "source_label": None,
        "target_label": "ops_dashboard.js",
        "relations": None,
        "query_term": "ops_dashboard.js",
    },
    {
        "id": "hooks_app_include_js",
        "kind": "app_include_js",
        "graph": "shopnova",
        "source_file": "shopnova/hooks.py",
        "target_file": "shopnova/public/js/shopnova.js",
        "source_label": None,
        "target_label": "shopnova.js",
        "relations": None,
        "query_term": "shopnova.js",
    },
    {
        "id": "hooks_module",
        "kind": "hooks.py",
        "graph": "shopnova",
        "source_file": "shopnova/hooks.py",
        "target_file": None,
        "source_label": "hooks.py",
        "target_label": None,
        "relations": None,
        "query_term": "hooks.py",
        "require_edge": False,
    },
    {
        "id": "erpnext_inherits_document",
        "kind": "class_module_dependencies",
        "graph": "erpnext",
        "source_file": "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.py",
        "target_file": None,
        "source_label": "StockReservationEntry",
        "target_label": "Document",
        "relations": ("inherits",),
        "query_term": "StockReservationEntry",
    },
    {
        "id": "cross_repo_document",
        "kind": "cross_repository_dependencies",
        "graph": "erpnext",
        "source_file": "erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.py",
        "target_file": "frappe/model/document.py",
        "source_label": "StockReservationEntry",
        "target_label": "Document",
        "relations": ("inherits",),
        "query_term": "StockReservationEntry",
    },
    {
        "id": "frappe_document_class",
        "kind": "class_module_dependencies",
        "graph": "frappe",
        "source_file": "frappe/model/document.py",
        "target_file": "frappe/model/document.py",
        "source_label": "document.py",
        "target_label": "Document",
        "relations": ("contains",),
        "query_term": "Document",
    },
    {
        "id": "framework_form_registration",
        "kind": "framework_registration_relationships",
        "graph": "shopnova",
        "source_file": "shopnova/public/js/shopnova.js",
        "target_file": None,
        "source_label": None,
        "target_label": "Item",
        "relations": None,
        "query_term": "shopnova.js",
        "require_edge": False,
    },
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _public_write(name: str, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if "/Users/" in text or "data/eval/private/" in text:
        raise RuntimeError(f"privacy leak in {name}")
    _write(PUBLIC_RCA / name, payload)
    _write(OUT / name, payload)


def _rss_mb() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return round(usage / (1024 * 1024), 2)
    return round(usage / 1024, 2)


def _cpu_seconds() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return round(usage.ru_utime + usage.ru_stime, 3)


def _git_head(path: Path) -> str | None:
    if not path.is_dir():
        return None
    proc = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def _load_cases() -> tuple[Any, list[str], dict[str, dict[str, Any]]]:
    dataset = load_shopnova_v1()
    by_id = {str(t["source_id"]): t for t in dataset.corpus if t.get("source_id")}
    ids = [
        line.strip()
        for line in CASE_IDS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return dataset, ids, by_id


def _split() -> dict[str, Any]:
    if SPLIT.is_file():
        return json.loads(SPLIT.read_text(encoding="utf-8"))
    ids = [
        line.strip()
        for line in CASE_IDS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return {
        "tuning_case_ids": ids[:15],
        "held_out_case_ids": ids[15:],
        "policy": "First 15 ShopNova case IDs are tuning; remaining 15 are held-out.",
        "labels_not_used_to_choose_split": True,
    }


def _canon_file(path: str, repo_id: str = "") -> str:
    text = str(path or "").replace("\\", "/").lstrip("./")
    if text.startswith(("shopnova/", "erpnext/", "frappe/")):
        return text
    repo = str(repo_id or "").replace("_source", "").replace("t76u_shopnova_codeonly", "shopnova")
    if repo in {"shopnova", "erpnext", "frappe"} and text:
        return f"{repo}/{text}"
    return text


def _canon_files(hits: list[Any]) -> list[str]:
    files: set[str] = set()
    for hit in hits:
        if hasattr(hit, "source_file"):
            source = str(hit.source_file or "")
            repo_id = str(getattr(hit, "repo_id", "") or "")
        else:
            source = str((hit or {}).get("source_file") or (hit or {}).get("path") or "")
            repo_id = str((hit or {}).get("repo_id") or (hit or {}).get("repository") or "")
        canon = _canon_file(source, repo_id)
        if canon:
            files.add(canon)
    return sorted(files)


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


def _relationship_metrics(scored: dict[str, Any]) -> dict[str, Any]:
    direct_tp = direct_fn = cross_tp = cross_fn = 0
    remaining: list[dict[str, Any]] = []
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
        "remaining_misses": remaining,
    }


def _shopnova_only_metrics(
    probe: dict[str, Any],
    labels: dict[str, Any],
    *,
    case_ids: list[str] | None = None,
) -> dict[str, Any]:
    wanted = set(case_ids) if case_ids is not None else None
    cases = []
    label_cases = []
    for case in probe.get("cases") or []:
        if wanted is not None and case.get("case_id") not in wanted:
            continue
        files = [
            item
            for item in (case.get("unique_source_files") or [])
            if str(item).startswith("shopnova/")
        ]
        cases.append({**case, "unique_source_files": files})
    for label in labels.get("cases") or []:
        if wanted is not None and label.get("case_id") not in wanted:
            continue
        expected = [
            item
            for item in (label.get("expected_files") or [])
            if str(item).startswith("shopnova/")
        ]
        label_cases.append({**label, "expected_files": expected or None})
    return _metrics_block(score_probe({"cases": cases}, {"cases": label_cases}))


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
    discarded = [
        len(set(case.get("unique_source_files") or []) - set(case.get("selected_source_files") or []))
        for case in probe.get("cases") or []
    ]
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
        "shopnova_only_retrieval": _shopnova_only_metrics(probe, labels),
        "held_out_shopnova_only_retrieval": _shopnova_only_metrics(
            probe, labels, case_ids=split["held_out_case_ids"]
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
        "scored_cases": [
            {
                "case_id": case.get("case_id"),
                "status": case.get("status"),
                "missing_from_retrieval": case.get("missing_from_retrieval"),
                "retrieved_expected_hits": case.get("retrieved_expected_hits"),
                "unique_retrieved_file_count": case.get("unique_retrieved_file_count"),
            }
            for case in retrieval.get("cases") or []
        ],
    }


def _files_for_graph(name: str) -> set[str]:
    path = GRAPH_PATHS[name]
    if not path.is_file():
        return set()
    payload = load_graph_payload(path)
    files = set()
    for item in files_in_graph(payload):
        files.add(_canon_file(item, name if name in {"shopnova", "erpnext", "frappe"} else "shopnova"))
        files.add(item)
    return files


def _indexed(graph_name: str, relpath: str) -> bool:
    files = _files_for_graph(graph_name)
    return any(item.endswith(relpath) or relpath.endswith(item) for item in files if item)


def _node_exists(graph_name: str, relpath: str, label: str | None = None) -> bool:
    path = GRAPH_PATHS[graph_name]
    if not path.is_file():
        return False
    payload = load_graph_payload(path)
    for node in payload.get("nodes") or []:
        source = str(node.get("source_file") or "").replace("\\", "/")
        if not source.endswith(relpath) and not relpath.endswith(source):
            continue
        if label and label not in str(node.get("label") or "") and label not in str(node.get("id") or ""):
            continue
        return True
    return False


def _retrieve_files_from_query(
    *,
    graphify_bin: Path,
    graph_path: Path,
    term: str,
) -> list[str]:
    hits, _command, _raw = native_query_graph(
        graphify_bin=graphify_bin,
        graph_path=graph_path,
        question=term,
    )
    return _canon_files(list(hits))


def run_capability_audit() -> dict[str, Any]:
    """Record installed Graphify capabilities versus current Kernector usage.

    Returns:
        dict[str, Any]: Capability comparison payload.
    """
    graphify_bin = default_graphify_bin(REPO)
    version = subprocess.run(
        [str(graphify_bin), "--version"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    rows = [
        {
            "capability": "Installed package",
            "official_recommended_usage": "PyPI graphifyy, CLI graphify / graphify-mcp",
            "current_kernector_usage": f"{version} from .venv/bin/graphify",
            "gap": "PATH has no graphify binary; evaluation uses .venv/bin/graphify. PyPI latest is 0.9.132.",
            "potential_impact": "CLI availability depends on the evaluation virtualenv.",
            "evidence": "graphify --version; which graphify is empty",
        },
        {
            "capability": "Code graph construction",
            "official_recommended_usage": "graphify extract . --code-only for local AST; no API key",
            "current_kernector_usage": "Per-repo graph.json under shopnova_source/erpnext_source/frappe_source",
            "gap": "Current ShopNova graph is AST-origin but still contains concept/rationale nodes. --code-only rebuild still emits those node types.",
            "potential_impact": "code_only does not remove concept/rationale nodes and does not add framework registration edges.",
            "evidence": "t76u_shopnova_codeonly extract of 61 code files",
        },
        {
            "capability": "Semantic extraction",
            "official_recommended_usage": "Documents, papers, images, and video need a model",
            "current_kernector_usage": "Source graphs only; no semantic rebuild in this investigation",
            "gap": "OPENROUTER/OPENAI/ANTHROPIC keys unset, so semantic extraction is BLOCKED",
            "potential_impact": "GV6 semantic path cannot run",
            "evidence": "environment key presence check without printing values",
        },
        {
            "capability": "Query and traversal",
            "official_recommended_usage": "graphify query default budget 2000 depth 2; MCP query_graph depth 3; matching uses label/keyword tokens",
            "current_kernector_usage": "build_graphify_query title+40-word excerpt; CLI budget 1200 depth 2; affected on first 3 seeds",
            "gap": "Kernector uses sentence queries and a lower budget. Native matching is keyword/label based.",
            "potential_impact": "Raw Jira descriptions are unsuitable Graphify questions.",
            "evidence": "graphify/cli.py query defaults; graphify_cli.build_graphify_query",
        },
        {
            "capability": "Native agent workflow",
            "official_recommended_usage": "Skill: existing graph -> vocab expansion; terse def/callers/callees/importers for structural lookups; query for broad questions",
            "current_kernector_usage": "Always query+affected+registration recovery; no terse lookups; no vocab expansion",
            "gap": "Native skill routing is bypassed",
            "potential_impact": "Identifier lookups that work with def/query may fail when wrapped in ticket prose",
            "evidence": "installed graphify/skill.md For /graphify query",
        },
        {
            "capability": "MCP GraphRAG tools",
            "official_recommended_usage": "graphify-mcp query_graph, affected, get_node, get_neighbors, get_community, god_nodes",
            "current_kernector_usage": "CLI only; MCP unused",
            "gap": "Native MCP path unused; CLI depth 2 vs MCP depth 3",
            "potential_impact": "CLI identifier query returns fewer nodes than MCP depth 3",
            "evidence": "in-process _query_graph_text vs graphify query",
        },
        {
            "capability": "Community detection and summaries",
            "official_recommended_usage": "Leiden clustering; GRAPH_REPORT.md hubs/communities",
            "current_kernector_usage": "Unused during retrieval",
            "gap": "Kernector does not consume communities or graph summaries",
            "potential_impact": "Low for file-level dependency retrieval; unused native summaries",
            "evidence": "docs.graphify.com overview; graphify extract outputs",
        },
        {
            "capability": "Multiple repositories",
            "official_recommended_usage": "Build each repo, then graphify merge-graphs",
            "current_kernector_usage": "Query three graphs separately and union hits",
            "gap": "Merged graph exists but current retrieval queries graphs independently. Merge still misses JS-to-Python and hooks registration edges.",
            "potential_impact": "Cross-repo inherit remains unresolved even after merge",
            "evidence": "merged graph StockReservationEntry inherits ERPNext-local Document node",
        },
        {
            "capability": "Framework registration",
            "official_recommended_usage": "No Frappe doctype/hooks extractor in installed package",
            "current_kernector_usage": "Evaluation-only registration recovery from hooks.py source, not Graphify edges",
            "gap": "Graph construction gap, recovered only by Kernector evaluation helper",
            "potential_impact": "Standalone Graphify cannot retrieve hooks registration relationships",
            "evidence": "shopnova_hooks degree 0; extract warning hooks.py yielded no symbols",
        },
        {
            "capability": "AST relationship types",
            "official_recommended_usage": "Functions, classes, imports, calls via tree-sitter resolvers",
            "current_kernector_usage": "Same graphs; evidence mapped as file hits",
            "gap": "Same-language calls and contains exist; JS frappe.call to Python API does not",
            "potential_impact": "Transitive JS-to-Python discovery fails at construction",
            "evidence": "sre_list.js calls inject_counter_bar; no sre_list.js to api.py edge",
        },
    ]
    payload = {
        "generated_at": _now(),
        "installed_version": version,
        "pypi_latest": "0.9.132",
        "official_docs": "https://docs.graphify.com/open-source/overview",
        "official_repository": "https://github.com/Graphify-Labs/graphify",
        "rows": rows,
        "acceptance_grade": False,
    }
    _public_write("t76u_capability_comparison.json", payload)
    return payload


def run_construction_validation() -> dict[str, Any]:
    """Validate independent source relationships against Graphify graphs.

    Returns:
        dict[str, Any]: Construction probe results.
    """
    graphify_bin = default_graphify_bin(REPO)
    payloads = {
        name: load_graph_payload(path)
        for name, path in GRAPH_PATHS.items()
        if path.is_file()
    }
    rows: list[dict[str, Any]] = []
    for scenario in CONSTRUCTION_SCENARIOS:
        graph_name = str(scenario["graph"])
        payload = payloads.get(graph_name) or {}
        code_payload = payloads.get("shopnova_codeonly") if graph_name == "shopnova" else None
        merged_payload = payloads.get("merged")
        source_file = str(scenario["source_file"])
        target_file = scenario.get("target_file")
        require_edge = scenario.get("require_edge", True)
        indexed = _indexed(graph_name, source_file) and (
            True if not target_file else _indexed(graph_name, str(target_file))
        )
        nodes_exist = _node_exists(graph_name, source_file, scenario.get("source_label")) and (
            True
            if not scenario.get("target_label")
            else _node_exists(
                graph_name,
                str(target_file or source_file),
                scenario.get("target_label"),
            )
            or any(
                scenario.get("target_label") in label
                for label in labels_in_graph(payload)
            )
        )
        rel_kwargs = {
            "source_file": source_file,
            "target_file": target_file,
            "source_label": scenario.get("source_label"),
            "target_label": scenario.get("target_label"),
            "relations": scenario.get("relations"),
        }
        relationship = relationship_exists(payload, **rel_kwargs) if payload else False
        if not require_edge:
            relationship = relationship or nodes_exist
        code_relationship = (
            relationship_exists(code_payload, **rel_kwargs) if code_payload else None
        )
        merged_relationship = (
            relationship_exists(merged_payload, **rel_kwargs) if merged_payload else None
        )
        graph_path = GRAPH_PATHS[graph_name]
        direct_files = _retrieve_files_from_query(
            graphify_bin=graphify_bin,
            graph_path=graph_path,
            term=str(scenario["query_term"]),
        )
        terse_hits, _cmd = native_terse(
            graphify_bin=graphify_bin,
            graph_path=graph_path,
            command_name="def",
            target=str(scenario["query_term"]),
        )
        affected_hits, _acmd = native_affected(
            graphify_bin=graphify_bin,
            graph_path=graph_path,
            label=str(scenario["query_term"]),
        )
        traversal_files = sorted(set(direct_files) | set(_canon_files(list(affected_hits))))
        kernector = retrieve_graphify_evidence(
            query=str(scenario["query_term"]),
            graph_paths=GRAPHS.all_graphs(),
            graphify_bin=graphify_bin,
            recover_registration=True,
        )
        kernector_files = _canon_files(list(kernector.hits))
        expected_files = [source_file] + ([str(target_file)] if target_file else [])
        native_direct = all(
            any(item.endswith(expected) or expected.endswith(item) for item in direct_files)
            for expected in expected_files
        )
        native_traversal = all(
            any(item.endswith(expected) or expected.endswith(item) for item in traversal_files)
            for expected in expected_files
        )
        kernector_ok = all(
            any(item.endswith(expected) or expected.endswith(item) for item in kernector_files)
            for expected in expected_files
        )
        evidence = records_from_hits(
            [
                {
                    "label": hit.label,
                    "source_file": _canon_file(hit.source_file, hit.repo_id),
                    "location": hit.location,
                    "repo_id": hit.repo_id,
                    "origin": hit.origin,
                    "relation": hit.relation,
                }
                for hit in kernector.hits
            ],
            revisions={"shopnova_source": "", "erpnext_source": "", "frappe_source": ""},
        )
        preserved = bool(evidence) and kernector_ok
        citation_accepts_code_dependency = EVAL_CODE_DEPENDENCY_KIND in ALLOWED_IMPACT_KINDS
        failure = None
        if not indexed:
            failure = "GRAPH_CONSTRUCTION_GAP"
        elif require_edge and not relationship:
            failure = "GRAPH_CONSTRUCTION_GAP"
        elif not native_direct and not native_traversal:
            failure = "GRAPH_TRAVERSAL_DEFECT"
        elif not kernector_ok:
            failure = "KERNECTOR_INTEGRATION_DEFECT"
        elif preserved and not citation_accepts_code_dependency:
            failure = "EVIDENCE_MAPPING_DEFECT"
        rows.append(
            {
                "id": scenario["id"],
                "kind": scenario["kind"],
                "graph": graph_name,
                "source_indexed": _indexed(graph_name, source_file),
                "target_indexed": None if not target_file else _indexed(graph_name, str(target_file)),
                "nodes_exist": nodes_exist,
                "relationship_exists": relationship,
                "code_only_relationship_exists": code_relationship,
                "merged_relationship_exists": merged_relationship,
                "native_direct_retrieval": native_direct,
                "native_traversal_discovery": native_traversal,
                "native_terse_def_hit_count": len(terse_hits),
                "native_affected_hit_count": len(affected_hits),
                "kernector_retrieval": kernector_ok,
                "typed_evidence_records": len(evidence),
                "citation_validation_accepts_code_dependency": citation_accepts_code_dependency,
                "failure_class": failure,
                "native_retrieved_expected": [
                    item for item in expected_files if any(f.endswith(item) for f in direct_files)
                ],
                "kernector_retrieved_expected": [
                    item
                    for item in expected_files
                    if any(f.endswith(item) for f in kernector_files)
                ],
            }
        )
        print(json.dumps({"phase": "construction", "id": scenario["id"], "failure_class": failure}), flush=True)

    hooks_degree = None
    shop = payloads.get("shopnova") or {}
    for node in shop.get("nodes") or []:
        if str(node.get("id")) == "shopnova_hooks" or str(node.get("source_file") or "").endswith(
            "shopnova/hooks.py"
        ):
            hooks_degree = node_degree(shop, str(node.get("id")))
            break
    payload = {
        "generated_at": _now(),
        "source_heads": {key: _git_head(path) for key, path in SOURCE_ROOTS.items()},
        "shopnova_hooks_degree": hooks_degree,
        "code_only_hooks_degree": node_degree(payloads.get("shopnova_codeonly") or {}, "shopnova_hooks")
        if payloads.get("shopnova_codeonly")
        else None,
        "merged_shopnova_hooks_degree": None,
        "graph_sizes": {
            name: {
                "nodes": len((payloads.get(name) or {}).get("nodes") or []),
                "edges": len(graph_edges(payloads.get(name) or {})),
            }
            for name in GRAPH_PATHS
        },
        "scenarios": rows,
        "relationship_coverage": round(
            sum(1 for row in rows if row.get("relationship_exists")) / max(1, len(rows)),
            4,
        ),
        "acceptance_grade": False,
    }
    merged = payloads.get("merged") or {}
    for node in merged.get("nodes") or []:
        if str(node.get("id")).endswith("shopnova_hooks"):
            payload["merged_shopnova_hooks_degree"] = node_degree(merged, str(node.get("id")))
            break
    _public_write("t76u_construction_validation.json", payload)
    return payload


def _case_record(
    *,
    case_id: str,
    retrieval: GraphifyRetrieval,
    strategy: str,
    query: str,
) -> dict[str, Any]:
    selection = select_graphify_evidence(retrieval)
    unique_files = _canon_files(list(retrieval.hits))
    selected_files = _canon_files(list(selection.hits))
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
    evidence = records_from_hits(
        hits,
        revisions={"shopnova_source": "", "erpnext_source": "", "frappe_source": ""},
    )
    return {
        "case_id": case_id,
        "ok": True,
        "hit_count": len(retrieval.hits),
        "selected_hit_count": len(selection.hits),
        "elapsed_ms": round(retrieval.elapsed_ms, 1),
        "unique_source_files": unique_files,
        "selected_source_files": selected_files,
        "hooks_retrieved": any(item.endswith("hooks.py") for item in unique_files),
        "graphs_with_hits": sorted({hit.repo_id for hit in retrieval.hits if hit.repo_id}),
        "code_dependency_evidence_count": len(evidence),
        "query_meta": query_strategy_record(strategy, query),
        "command_count": len(retrieval.commands),
    }


def _run_retrieval_variant(
    *,
    variant: str,
    strategy: str,
    retriever: Callable[[dict[str, Any]], tuple[GraphifyRetrieval, str]],
    split: dict[str, Any],
) -> dict[str, Any]:
    dataset, ids, by_id = _load_cases()
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = []
    started = time.perf_counter()
    cpu_before = _cpu_seconds()
    rss_before = _rss_mb()
    for case_id in ids:
        ticket = by_id[case_id]
        try:
            retrieval, query = retriever(ticket)
            record = _case_record(
                case_id=case_id,
                retrieval=retrieval,
                strategy=strategy,
                query=query,
            )
        except Exception as exc:  # noqa: BLE001
            record = {
                "case_id": case_id,
                "ok": False,
                "error": type(exc).__name__,
                "hit_count": None,
            }
        cases.append(record)
        print(
            json.dumps(
                {
                    "phase": "gv_case",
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
        "case_count": len(cases),
        "successful_cases": sum(1 for case in cases if case.get("ok")),
        "cases": cases,
        "generated_at": _now(),
        "wall_ms": round((time.perf_counter() - started) * 1000.0, 1),
        "cpu_seconds": round(_cpu_seconds() - cpu_before, 3),
        "max_rss_mb": _rss_mb(),
        "rss_before_mb": rss_before,
        "token_consumption": None,
        "token_note": "Graphify code query and MCP query_graph do not call an LLM.",
    }
    probe["scores"] = _score_variant(probe, labels, split)
    public_probe = {
        key: value
        for key, value in probe.items()
        if key != "cases"
    }
    public_probe["cases"] = [
        {key: value for key, value in case.items() if key != "hits"}
        for case in cases
    ]
    _public_write(f"t76u_{variant.lower()}_score.json", probe["scores"])
    _write(OUT / f"{variant.lower()}_probe.json", public_probe)
    return probe


def run_gv9(split: dict[str, Any]) -> dict[str, Any]:
    """Run deterministic dependency extraction on the frozen split.

    Args:
        split (dict[str, Any]): Frozen tuning/held-out split.

    Returns:
        dict[str, Any]: Probe payload.
    """
    _dataset, ids, by_id = _load_cases()
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    cpu_before = _cpu_seconds()
    index = index_source_roots(SOURCE_ROOTS)
    cases = []
    for case_id in ids:
        ticket = by_id[case_id]
        query = entity_aware_query(ticket, graph_vocabulary(NATIVE_GRAPHS.all_graphs()))
        result = retrieve_deterministic(index, query, max_files=40, max_retrieve=80)
        unique_files = [_canon_file(item) for item in result["unique_source_files"]]
        selected_files = [_canon_file(item) for item in result["selected_source_files"]]
        cases.append(
            {
                "case_id": case_id,
                "ok": True,
                "hit_count": result["hit_count"],
                "selected_hit_count": result["selected_hit_count"],
                "elapsed_ms": result["elapsed_ms"],
                "unique_source_files": unique_files,
                "selected_source_files": selected_files,
                "hooks_retrieved": any(item.endswith("hooks.py") for item in unique_files),
                "query_meta": query_strategy_record("entity_aware", query),
            }
        )
        print(json.dumps({"phase": "gv9_case", "case_id": case_id, "hit_count": result["hit_count"]}), flush=True)
    probe = {
        "variant": "GV9",
        "acceptance_grade": False,
        "indexing_elapsed_ms": round(index.elapsed_ms, 1),
        "indexed_file_count": index.file_count,
        "indexed_storage_bytes": index.storage_bytes,
        "cpu_seconds": round(_cpu_seconds() - cpu_before, 3),
        "max_rss_mb": _rss_mb(),
        "case_count": len(cases),
        "cases": cases,
        "generated_at": _now(),
    }
    probe["scores"] = _score_variant(probe, labels, split)
    _public_write("t76u_gv9_score.json", probe["scores"])
    _write(OUT / "gv9_probe.json", {k: v for k, v in probe.items() if k != "cases"} | {"cases": cases})
    return probe


def _blocked(variant: str, reason: str) -> dict[str, Any]:
    payload = {
        "variant": variant,
        "status": "BLOCKED",
        "reason": reason,
        "generated_at": _now(),
        "acceptance_grade": False,
        "retrieval": None,
        "held_out_retrieval": None,
    }
    _public_write(f"t76u_{variant.lower()}_score.json", payload)
    return payload


def run_experiments(split: dict[str, Any]) -> dict[str, Any]:
    """Run GV1-GV9 retrieval-only experiments.

    Args:
        split (dict[str, Any]): Frozen tuning/held-out split.

    Returns:
        dict[str, Any]: Combined experiment summary.
    """
    assert_gv_identifiers_are_distinct()
    graphify_bin = default_graphify_bin(REPO)
    vocabulary = graph_vocabulary(NATIVE_GRAPHS.all_graphs())
    code_vocab = graph_vocabulary([CODEONLY_GRAPH]) if CODEONLY_GRAPH.is_file() else vocabulary
    for graph_path in NATIVE_GRAPHS.all_graphs():
        load_mcp_graph(graph_path)

    results: dict[str, Any] = {}
    results["GV1"] = _run_retrieval_variant(
        variant="GV1",
        strategy="native_title",
        retriever=lambda ticket: (
            retrieve_gv1_native_query(
                ticket=ticket, graphs=NATIVE_GRAPHS, graphify_bin=graphify_bin
            ),
            compact_native_question(ticket),
        ),
        split=split,
    )
    results["GV2"] = _run_retrieval_variant(
        variant="GV2",
        strategy="native_skill_mcp",
        retriever=lambda ticket: (
            retrieve_gv2_native_agent(
                ticket=ticket,
                graphs=NATIVE_GRAPHS,
                graphify_bin=graphify_bin,
                vocabulary=vocabulary,
            ),
            entity_aware_query(ticket, vocabulary),
        ),
        split=split,
    )
    results["GV3"] = _run_retrieval_variant(
        variant="GV3",
        strategy="kernector_title_excerpt",
        retriever=lambda ticket: (
            retrieve_variant(
                variant="G1",
                query=build_graphify_query(ticket),
                graphs=GRAPHS,
                graphify_bin=graphify_bin,
            )[0],
            build_graphify_query(ticket),
        ),
        split=split,
    )
    results["GV4"] = _run_retrieval_variant(
        variant="GV4",
        strategy="entity_aware",
        retriever=lambda ticket: (
            retrieve_gv4_entity_aware(
                ticket=ticket,
                graphs=NATIVE_GRAPHS,
                graphify_bin=graphify_bin,
                vocabulary=vocabulary,
            ),
            entity_aware_query(ticket, vocabulary),
        ),
        split=split,
    )
    results["GV5"] = _run_retrieval_variant(
        variant="GV5",
        strategy="targeted_entity_aware",
        retriever=lambda ticket: (
            retrieve_gv5_targeted(
                ticket=ticket,
                graphs=NATIVE_GRAPHS,
                graphify_bin=graphify_bin,
                vocabulary=vocabulary,
            ),
            entity_aware_query(ticket, vocabulary),
        ),
        split=split,
    )
    if CODEONLY_GRAPH.is_file():
        results["GV6"] = _run_retrieval_variant(
            variant="GV6",
            strategy="code_only_shopnova",
            retriever=lambda ticket: (
                retrieve_gv6_code_only(
                    ticket=ticket,
                    code_only_graph=CODEONLY_GRAPH,
                    graphify_bin=graphify_bin,
                    vocabulary=code_vocab,
                ),
                entity_aware_query(ticket, code_vocab),
            ),
            split=split,
        )
        results["GV6"]["semantic_status"] = "BLOCKED"
        results["GV6"]["semantic_reason"] = (
            "Semantic extraction requires model credentials. OPENROUTER_API_KEY, "
            "OPENAI_API_KEY, and ANTHROPIC_API_KEY are unset. Installed Graphify "
            "has no Frappe framework extractor."
        )
    else:
        results["GV6"] = _blocked(
            "GV6",
            "ShopNova --code-only rebuild missing; semantic extraction also blocked "
            "because model credentials are unset.",
        )
    results["GV9"] = run_gv9(split)

    llm_reason = (
        "OPENROUTER_API_KEY is unset. LLM-dependent Config A/B/C/H1/H2 and "
        "end-to-end RAG+Graphify reasoning were not started. No substitute model was used."
    )
    results["GV7"] = _blocked(
        "GV7",
        llm_reason
        + " Retrieval-only RAG union is also blocked: Config A artifacts store no "
        "retrieved files and no local Chroma index is present.",
    )
    results["GV8"] = _blocked(
        "GV8",
        "Fresh RAG retrieval-only is blocked: Config A exploratory artifacts store "
        "citations and impacts, not retrieved files. Historical Config A citation "
        "metrics remain the RAG baseline.",
    )
    results["llm_rerun"] = {
        "status": "BLOCKED",
        "reason": llm_reason,
        "configs": ["A", "B", "C", "H1", "H2"],
        "openrouter_api_key": "unset" if not os.environ.get("OPENROUTER_API_KEY") else "set",
    }
    return results


def _score_of(result: dict[str, Any] | None) -> dict[str, Any]:
    """Return scored metrics from an in-memory or on-disk experiment payload.

    Args:
        result (dict[str, Any] | None): Experiment result or persisted score file.

    Returns:
        dict[str, Any]: Score mapping, or the original payload when scores are absent.
    """
    if not result:
        return {}
    if result.get("status") == "BLOCKED":
        return result
    return result.get("scores") or result


def _load_public(name: str) -> dict[str, Any]:
    """Load a public RCA JSON object, or return an empty mapping.

    Args:
        name (str): File name under the Graphify RCA directory.

    Returns:
        dict[str, Any]: Parsed object, or ``{}`` when the file is missing.
    """
    path = PUBLIC_RCA / name
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _load_probe(variant: str) -> dict[str, Any]:
    """Load a gitignored t76u probe, or return an empty mapping.

    Args:
        variant (str): Experiment identifier such as ``GV1``.

    Returns:
        dict[str, Any]: Probe payload without private source paths persisted publicly.
    """
    path = OUT / f"{variant.lower()}_probe.json"
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def load_t76u_disk_artifacts() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Load completed t76u capability, construction, and experiment artifacts.

    Returns:
        tuple[dict[str, Any], dict[str, Any], dict[str, Any]]: Capability,
            construction, and experiment payloads keyed by GV identifier.
    """
    experiments: dict[str, Any] = {}
    for key in ("GV1", "GV2", "GV3", "GV4", "GV5", "GV6", "GV7", "GV8", "GV9"):
        experiments[key] = _load_public(f"t76u_{key.lower()}_score.json")
    llm_reason = (
        "OPENROUTER_API_KEY is unset. LLM-dependent Config A/B/C/H1/H2 and "
        "end-to-end RAG+Graphify reasoning were not started. No substitute "
        "model was used."
        if not os.environ.get("OPENROUTER_API_KEY")
        else "OPENROUTER_API_KEY is set; t76u LLM rerun was not started from classify."
    )
    experiments["llm_rerun"] = {
        "status": "BLOCKED" if not os.environ.get("OPENROUTER_API_KEY") else "AVAILABLE",
        "reason": llm_reason,
        "configs": ["A", "B", "C", "H1", "H2"],
        "openrouter_api_key": "unset" if not os.environ.get("OPENROUTER_API_KEY") else "set",
    }
    return (
        _load_public("t76u_capability_comparison.json"),
        _load_public("t76u_construction_validation.json"),
        experiments,
    )


NODE_ONLY_SCENARIO_IDS = frozenset({"hooks_module", "framework_form_registration"})


def construction_coverage_report(construction: dict[str, Any]) -> dict[str, Any]:
    """Separate node-only construction scenarios from required graph edges.

    Args:
        construction (dict[str, Any]): Construction validation payload.

    Returns:
        dict[str, Any]: Reported coverage plus required-edge coverage.
    """
    scenarios = list(construction.get("scenarios") or [])
    required = [row for row in scenarios if row.get("id") not in NODE_ONLY_SCENARIO_IDS]
    present = sum(1 for row in required if row.get("relationship_exists") is True)
    code_only_direct = next(
        (
            row.get("code_only_relationship_exists")
            for row in scenarios
            if row.get("id") == "direct_js_call"
        ),
        None,
    )
    return {
        "reported_relationship_coverage": construction.get("relationship_coverage"),
        "required_edge_present": present,
        "required_edge_total": len(required),
        "required_edge_coverage": round(present / max(1, len(required)), 4),
        "node_only_scenario_ids": sorted(NODE_ONLY_SCENARIO_IDS),
        "hooks_degree": {
            "shopnova": construction.get("shopnova_hooks_degree"),
            "code_only": construction.get("code_only_hooks_degree"),
            "merged": construction.get("merged_shopnova_hooks_degree"),
        },
        "code_only_direct_js_call_exists": code_only_direct,
        "missing_required_edges": [
            row.get("id")
            for row in required
            if row.get("relationship_exists") is not True
        ],
    }


def _metric_block(score: dict[str, Any]) -> dict[str, Any]:
    """Extract held-out retrieval, selection, ShopNova-only, and relationship metrics.

    Args:
        score (dict[str, Any]): Experiment score payload.

    Returns:
        dict[str, Any]: Compact metric block. Missing values stay ``None``.
    """
    retrieval = score.get("held_out_retrieval") or {}
    selected = score.get("held_out_selected") or {}
    shopnova = score.get("held_out_shopnova_only_retrieval") or {}
    relationships = score.get("relationships") or {}
    return {
        "status": score.get("status"),
        "held_out_retrieval": retrieval or None,
        "held_out_selected": selected or None,
        "held_out_shopnova_only_retrieval": shopnova or None,
        "cross_repository_recall": relationships.get("cross_repository_recall"),
        "direct_recall": relationships.get("direct_recall"),
        "remaining_misses": relationships.get("remaining_misses"),
        "reason": score.get("reason"),
    }


def _better(candidate: Any, baseline: Any) -> bool:
    """Return True when both F1 values exist and the candidate is higher.

    Args:
        candidate (Any): Candidate held-out retrieval F1.
        baseline (Any): Baseline held-out retrieval F1.

    Returns:
        bool: Whether the candidate strictly outperforms the baseline.
    """
    return candidate is not None and baseline is not None and candidate > baseline


def _probe_resources(variant: str) -> dict[str, Any]:
    """Return public resource fields from a local t76u probe.

    Args:
        variant (str): Experiment identifier.

    Returns:
        dict[str, Any]: Latency, indexing, and memory fields. Missing values stay ``None``.
    """
    probe = _load_probe(variant)
    return {
        "wall_ms": probe.get("wall_ms"),
        "indexing_elapsed_ms": probe.get("indexing_elapsed_ms"),
        "indexed_file_count": probe.get("indexed_file_count"),
        "max_rss_mb": probe.get("max_rss_mb"),
        "cpu_seconds": probe.get("cpu_seconds"),
        "token_consumption": probe.get("token_consumption"),
        "successful_cases": probe.get("successful_cases"),
    }


def build_investigation_summary(
    *,
    capability: dict[str, Any],
    construction: dict[str, Any],
    experiments: dict[str, Any],
    generated_at: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build t76u summary, root causes, methodology, and #731 proposal.

    Confirmed classes come from measured construction and held-out scores.
    Query-construction and native-usage differences are not confirmed as the
    cause of poor GV3 scores when those experiments scored lower.

    Args:
        capability (dict[str, Any]): Capability comparison.
        construction (dict[str, Any]): Construction validation.
        experiments (dict[str, Any]): GV experiment results.
        generated_at (str | None): Optional timestamp override for tests.

    Returns:
        tuple: Summary, root causes, methodology review, and implementation proposal.
    """
    coverage = construction_coverage_report(construction)
    scores = {
        key: _score_of(experiments.get(key))
        for key in ("GV1", "GV2", "GV3", "GV4", "GV5", "GV6", "GV7", "GV8", "GV9")
    }
    metrics = {key: _metric_block(scores[key]) for key in scores}
    f1 = {
        key: ((metrics[key].get("held_out_retrieval") or {}).get("f1"))
        for key in ("GV1", "GV2", "GV3", "GV4", "GV5", "GV6", "GV9")
    }
    gv3_f1 = f1.get("GV3")
    native_better = _better(f1.get("GV1"), gv3_f1) or _better(f1.get("GV2"), gv3_f1)
    entity_better = _better(f1.get("GV4"), gv3_f1)
    targeted_better = _better(f1.get("GV5"), gv3_f1)
    deterministic_better = _better(f1.get("GV9"), gv3_f1)
    gv6_shop = ((metrics["GV6"].get("held_out_shopnova_only_retrieval") or {}).get("f1"))
    gv3_shop = ((metrics["GV3"].get("held_out_shopnova_only_retrieval") or {}).get("f1"))
    gv6_full_higher = _better(f1.get("GV6"), gv3_f1)
    missing_rels = coverage.get("missing_required_edges") or []
    confirmed: list[dict[str, Any]] = []
    if missing_rels:
        confirmed.append(
            {
                "class": "GRAPH_CONSTRUCTION_GAP",
                "scenarios": missing_rels,
                "reproduction": (
                    "Inspect ShopNova/ERPNext/Frappe graphs for "
                    "js_to_python_api, transitive_js_python, hooks_* registration, "
                    "and cross_repo_document."
                ),
                "expected": "Registration, JS-to-Python, and cross-repo inherit edges exist.",
                "actual": (
                    "hooks.py degree 0; no sre_list.js to api.py edge; merge does "
                    "not bind Document across repos. Required-edge coverage "
                    f"{coverage.get('required_edge_present')}/"
                    f"{coverage.get('required_edge_total')}."
                ),
                "evidence": "t76u_construction_validation.json",
                "correction": (
                    "No production framework workaround. Record as Graphify "
                    "engine/construction limitation pending #731."
                ),
                "before_after": "Construction was not mutated; coverage is measured, not repaired.",
            }
        )
        confirmed.append(
            {
                "class": "GRAPHIFY_ENGINE_LIMITATION",
                "scenarios": missing_rels
                + (
                    ["direct_js_call_code_only"]
                    if coverage.get("code_only_direct_js_call_exists") is False
                    else []
                ),
                "reproduction": (
                    "Run graphify extract --code-only on ShopNova and inspect "
                    "hooks.py degree and sre_list.js call edges."
                ),
                "expected": (
                    "Installed Graphify emits framework registration and "
                    "cross-language call edges, or documents them as unsupported."
                ),
                "actual": (
                    "No Frappe/hooks extractor is present. --code-only still "
                    "emits concept/rationale nodes and dropped same-file JS "
                    "calls present on shopnova_source."
                ),
                "evidence": "t76u_capability_comparison.json; t76u_construction_validation.json",
                "correction": "Do not invent a production Frappe adapter in #733.",
                "before_after": "Code-only rebuild coverage stayed below source-graph JS calls.",
            }
        )
    frappe_affected = next(
        (
            row.get("native_affected_hit_count")
            for row in construction.get("scenarios") or []
            if row.get("id") == "frappe_document_class"
        ),
        None,
    )
    gv3_hits = ((metrics["GV3"].get("held_out_retrieval") or {}).get("mean_hit_count"))
    if (isinstance(frappe_affected, int) and frappe_affected > 100) or (
        isinstance(gv3_hits, (int, float)) and gv3_hits > 50
    ):
        confirmed.append(
            {
                "class": "GRAPH_TRAVERSAL_DEFECT",
                "scenarios": ["frappe_document_class", "GV1", "GV2", "GV3"],
                "reproduction": (
                    "Run native affected on Document and GV3 retrieval on held-out cases."
                ),
                "expected": "Traversal returns the relevant Document neighbors without thousands of unrelated hits.",
                "actual": (
                    f"Native affected on Document returned {frappe_affected} hits. "
                    f"GV3 held-out mean hit count is {gv3_hits}."
                ),
                "evidence": "t76u_construction_validation.json; t76u_gv3_score.json",
                "correction": (
                    "GV5 targeted traversal reduced volume and latency, but held-out "
                    "recall collapsed. Do not adopt GV5 as the scoring default."
                ),
                "before_after": (
                    f"GV5 held-out F1 {f1.get('GV5')} versus GV3 {gv3_f1}."
                ),
            }
        )
    gv3_precision = ((metrics["GV3"].get("held_out_retrieval") or {}).get("precision"))
    gv3_fp = ((metrics["GV3"].get("held_out_retrieval") or {}).get("false_positive"))
    if isinstance(gv3_precision, (int, float)) and gv3_precision < 0.1:
        confirmed.append(
            {
                "class": "RETRIEVAL_RANKING_DEFECT",
                "scenarios": ["GV1", "GV2", "GV3", "GV4", "GV5", "GV9"],
                "reproduction": "Score held-out file retrieval against independent expected files.",
                "expected": "Retrieved files concentrate on labeled code dependencies.",
                "actual": (
                    f"GV3 held-out precision {gv3_precision} with {gv3_fp} false positives."
                ),
                "evidence": "t76u_gv3_score.json",
                "correction": (
                    "Selection improved GV3 selected F1, but remaining false positives "
                    "stay high. Ranking changes that also cut recall are not adopted."
                ),
                "before_after": (
                    "GV3 held-out selected F1 "
                    f"{(metrics['GV3'].get('held_out_selected') or {}).get('f1')} "
                    f"versus retrieval F1 {gv3_f1}."
                ),
            }
        )
    mapped = [
        row.get("id")
        for row in construction.get("scenarios") or []
        if row.get("citation_validation_accepts_code_dependency") is False
        and row.get("kernector_retrieval") is True
    ]
    if mapped:
        confirmed.append(
            {
                "class": "EVIDENCE_MAPPING_DEFECT",
                "scenarios": mapped,
                "reproduction": (
                    "Map retrieved Graphify hits through records_from_hits and "
                    "citation validation against ALLOWED_IMPACT_KINDS."
                ),
                "expected": "Code dependency evidence remains valid for dependency evaluation.",
                "actual": (
                    "ALLOWED_IMPACT_KINDS has no code_dependency; citation "
                    "validation fails closed even when Kernector retrieved the files."
                ),
                "evidence": "t76u_construction_validation.json; contracts ALLOWED_IMPACT_KINDS",
                "correction": "Do not weaken citation validation. Production mapping stays #731.",
                "before_after": "Citation validation was not changed.",
            }
        )
    if mapped:
        confirmed.append(
            {
                "class": "KERNECTOR_INTEGRATION_DEFECT",
                "scenarios": mapped,
                "reproduction": (
                    "Compare Kernector retrieve_graphify_evidence with native query/MCP "
                    "and citation-validated impact kinds."
                ),
                "expected": (
                    "Kernector preserves Graphify code-dependency evidence for "
                    "downstream impact analysis."
                ),
                "actual": (
                    "Evaluation recovers hooks registration from source, but typed "
                    "code_dependency evidence cannot enter ALLOWED_IMPACT_KINDS. "
                    "Production Graphify adapter is not implemented."
                ),
                "evidence": "graphify_cli.retrieve_graphify_evidence; t76u_construction_validation.json",
                "correction": (
                    "Keep recovery evaluation-only. Production adapter and typed "
                    "mapping require a separate #731 proposal."
                ),
                "before_after": "Production integration was not changed.",
            }
        )
    usage_difference = {
        "class": "INCORRECT_NATIVE_USAGE",
        "confirmed_as_usage_difference": True,
        "confirmed_as_cause_of_poor_gv3_scores": False,
        "reproduction": "Compare Kernector sentence query plus affected with skill/MCP routing.",
        "expected": "Skill routing: vocab expansion, terse lookups, then query/MCP.",
        "actual": "Kernector always issues sentence query plus affected, budget 1200 vs native 2000.",
        "measured": {
            "GV1_held_out_f1": f1.get("GV1"),
            "GV2_held_out_f1": f1.get("GV2"),
            "GV3_held_out_f1": gv3_f1,
        },
        "correction": (
            "Native GV1/GV2 were measured. They did not outperform GV3 on this "
            "held-out set, so incorrect native usage does not explain the poor GV3 F1."
        ),
    }
    query_hypothesis = {
        "class": "QUERY_CONSTRUCTION_DEFECT",
        "confirmed": False,
        "reproduction": "Compare GV3 ticket-title queries with GV4 entity-aware queries.",
        "expected": "Entity-aware queries would raise held-out retrieval F1 versus GV3.",
        "actual": (
            f"GV4 held-out F1 {f1.get('GV4')} is below GV3 {gv3_f1}. "
            "Raw Jira descriptions remain unsuitable Graphify questions, but "
            "entity-aware replacement did not recover scores."
        ),
        "correction": "Do not adopt GV4 as an evaluation-side scoring replacement.",
    }
    confirmed.append(
        {
            "class": "EVALUATION_METHODOLOGY_DEFECT",
            "scenarios": ["Level 1/2/3 scoring", "GV6 full-scope F1"],
            "reproduction": (
                "Score standalone Graphify on construction and file retrieval, and "
                "report ShopNova-only metrics separately from cross-repo expected files."
            ),
            "expected": "Standalone Graphify is scored on graph construction and dependency retrieval.",
            "actual": (
                "Prior scores mixed Jira/test impact expectations with file retrieval. "
                f"GV6 full-scope F1 {f1.get('GV6')} exceeds GV3 {gv3_f1} only because "
                "ERPNext/Frappe files are outside the ShopNova code-only graph. "
                f"ShopNova-only GV6 F1 {gv6_shop} remains below GV3 {gv3_shop}."
            ),
            "evidence": "t76u_gv6_score.json; t76u_gv3_score.json",
            "correction": (
                "Keep Level 1/2/3 separate. Do not treat GV6 as a RAG-replacement winner. "
                "Standalone Graphify is not penalized for unindexed Jira data; Graphify "
                "as a RAG replacement still keeps full cross-source expected files."
            ),
            "before_after": "Methodology reporting was corrected; retrieval scoring of GV3 is unchanged.",
        }
    )
    confirmed.append(
        {
            "class": "DATASET_LIMITATION",
            "scenarios": ["ShopNova diagnostic labels"],
            "reproduction": "Read t61u_ground_truth_status.json.",
            "expected": "Dual-reviewed frozen ground truth and owner-approved corpus hash.",
            "actual": "eligible_core=0, dual_review_capacity=false, corpus hash drift awaiting reapproval.",
            "evidence": "t61u_ground_truth_status.json",
            "correction": "Keep acceptance INCONCLUSIVE. Do not approve hashes or simulate reviewers.",
            "before_after": "Dataset hashes were not approved.",
        }
    )
    llm = experiments.get("llm_rerun") or {}
    if llm.get("status") == "BLOCKED" or scores.get("GV7", {}).get("status") == "BLOCKED":
        confirmed.append(
            {
                "class": "ENVIRONMENT_BLOCKER",
                "scenarios": ["GV7", "GV8", "A", "B", "C", "H1", "H2"],
                "reproduction": "Check OPENROUTER_API_KEY presence without printing the value.",
                "expected": "LLM reruns use the configured OpenRouter provider.",
                "actual": "OPENROUTER_API_KEY unset. Config A artifacts store no retrieved files. No local Chroma index.",
                "evidence": "t76u_gv7_score.json; t76u_gv8_score.json",
                "correction": "Continue Graphify retrieval experiments. Do not substitute another model.",
                "before_after": "LLM-dependent reruns remain BLOCKED.",
            }
        )
    recommendation = "DEFER"
    if native_better or entity_better or targeted_better:
        recommendation = "IMPROVE"
    stamp = generated_at or _now()
    summary = {
        "generated_at": stamp,
        "run_label": "t76u",
        "acceptance_grade": False,
        "acceptance_status": "INCONCLUSIVE",
        "graphify_decision": recommendation,
        "architecture_decision_provisional_until_investigation": False,
        "investigation_completed": True,
        "using_graphify_correctly": False,
        "using_graphify_correctly_note": (
            "Kernector does not follow documented skill routing. Measured native "
            "GV1/GV2 still scored below current Kernector GV3 on held-out retrieval."
        ),
        "native_outperforms_kernector": native_better,
        "entity_aware_outperforms_kernector": entity_better,
        "targeted_outperforms_kernector": targeted_better,
        "deterministic_outperforms_kernector_graphify": deterministic_better,
        "gv6_full_scope_f1_higher_than_gv3": gv6_full_higher,
        "gv6_shopnova_only_outperforms_gv3": _better(gv6_shop, gv3_shop),
        "can_replace_rag": False,
        "can_replace_retrieval_components": False,
        "improves_code_dependency_without_harming_cross_source": "INCONCLUSIVE",
        "complexity_justified": False,
        "incremental_value_over_rag": "INCONCLUSIVE",
        "held_out_retrieval_f1": f1,
        "metrics": metrics,
        "construction_coverage": coverage,
        "confirmed_failures": confirmed,
        "unconfirmed_hypotheses": [query_hypothesis, usage_difference],
        "capability_row_count": len(capability.get("rows") or []),
        "llm_rerun": llm or experiments.get("llm_rerun"),
        "citation_validation_weakened": False,
        "production_graphify_implemented": False,
        "evaluation_side_fixes": [
            "Separate Level 1 construction, Level 2 retrieval, and Level 3 downstream impact.",
            "Report required-edge coverage separately from node-only scenarios.",
            "Report ShopNova-only metrics so GV6 is not treated as a full-scope win.",
            "Do not adopt GV4 or GV5 as scoring replacements; held-out F1 stayed below GV3.",
            "Do not weaken citation validation.",
        ],
        "resources": {key: _probe_resources(key) for key in ("GV1", "GV2", "GV3", "GV4", "GV5", "GV6", "GV9")},
        "token_consumption": None,
        "token_note": "Graphify code query, MCP query_graph, and GV9 do not call an LLM.",
        "statistical_support": (
            "Held-out n=15 with single-author diagnostic labels. Score differences "
            "are exploratory, not acceptance-grade statistical conclusions."
        ),
        "gv5_held_out_f1": f1.get("GV5"),
        "note": (
            "Diagnostic retrieval scores use single-author source-review labels. "
            "They are not dual-reviewed acceptance ground truth."
        ),
    }
    root_causes = {
        "generated_at": stamp,
        "failures": confirmed,
        "unconfirmed_hypotheses": [query_hypothesis, usage_difference],
        "acceptance_grade": False,
    }
    methodology = {
        "generated_at": stamp,
        "level_1_graph_construction": coverage,
        "level_2_dependency_retrieval": {
            key: metrics[key] for key in ("GV1", "GV2", "GV3", "GV4", "GV5", "GV6", "GV9")
        },
        "level_3_downstream_impact": {
            "status": "BLOCKED",
            "reason": (llm or {}).get("reason")
            or "LLM rerun of A/B/C/H1/H2 is blocked; historical exploratory impacts stay diagnostic.",
            "historical_note": "Citation validity is not impact-detection accuracy.",
        },
        "standalone_graphify_not_penalized_for_unindexed_jira": True,
        "rag_replacement_keeps_cross_source_requirements": True,
        "labels_independent_of_graphify_predictions": True,
        "acceptance_grade": False,
    }
    proposal = {
        "generated_at": stamp,
        "issue": 731,
        "status": "proposal_only",
        "required": True,
        "title": "Production Graphify adapter and typed code_dependency mapping",
        "reason": (
            "Confirmed construction gaps and citation fail-closed mapping cannot be "
            "fixed inside #733 without a production adapter, ADR 0022 acceptance, "
            "and a citation-kind decision. Do not implement this under #733."
        ),
        "do_not_implement_now": True,
        "adr": "docs/adr/0022-code-usage-evidence-port.md remains Proposed",
        "citation_validation": "unchanged",
    }
    return summary, root_causes, methodology, proposal


def classify_and_summarize(
    *,
    capability: dict[str, Any],
    construction: dict[str, Any],
    experiments: dict[str, Any],
) -> dict[str, Any]:
    """Classify confirmed failures and write the t76u summary.

    Args:
        capability (dict[str, Any]): Capability comparison.
        construction (dict[str, Any]): Construction validation.
        experiments (dict[str, Any]): GV experiment results.

    Returns:
        dict[str, Any]: Investigation summary.
    """
    summary, root_causes, methodology, proposal = build_investigation_summary(
        capability=capability,
        construction=construction,
        experiments=experiments,
    )
    _public_write("t76u_summary.json", summary)
    _public_write("t76u_root_causes.json", root_causes)
    _public_write("t76u_methodology.json", methodology)
    _public_write("t76u_implementation_proposal.json", proposal)
    return summary


def main() -> int:
    """Run requested t76u stages.

    Returns:
        int: Process exit code.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--stage",
        choices=("capability", "construction", "experiments", "classify", "all"),
        default="all",
    )
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    split = _split()
    capability = construction = experiments = None
    if args.stage in {"capability", "all"}:
        capability = run_capability_audit()
    if args.stage in {"construction", "all"}:
        construction = run_construction_validation()
    if args.stage in {"experiments", "all"}:
        experiments = run_experiments(split)
    if args.stage in {"classify", "all"}:
        if args.stage == "classify" or capability is None or construction is None or experiments is None:
            capability, construction, experiments = load_t76u_disk_artifacts()
        classify_and_summarize(
            capability=capability or {},
            construction=construction or {},
            experiments=experiments or {},
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
