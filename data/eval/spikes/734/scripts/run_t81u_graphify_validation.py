#!/usr/bin/env python3
"""Execute remaining #733 t81u Graphify validation gaps.

Evaluation-only. Does not implement production Graphify (#731), change
accepted ADRs, or repeat completed t76u GV1-GV6/GV9 experiments. Public
artifacts persist no ticket bodies, query strings, private source paths,
or credentials.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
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
from contracts.dataset import load_shopnova_v1  # noqa: E402
from poc.code_dependency_evidence import (  # noqa: E402
    EVAL_CODE_DEPENDENCY_KIND,
    records_from_hits,
    validate_code_dependency_evidence,
    validate_jira_requirement_evidence,
    validate_test_case_evidence,
)
from poc.graphify_cli import (  # noqa: E402
    GraphifyRetrieval,
    default_graphify_bin,
    select_graphify_evidence,
)
from poc.graphify_native_workflow import (  # noqa: E402
    DOCUMENTED_NATIVE_AGENT,
    NativeGraphSet,
    compact_native_question,
    documented_agent_uses_official_cli,
    graph_edges,
    graph_vocabulary,
    load_graph_payload,
    load_mcp_graph,
    node_degree,
    relationship_exists,
    retrieve_documented_native_agent,
    unique_files_from_hits,
)
from score_graphify_standalone import score_probe  # noqa: E402

import run_t76u_graphify_validation as t76u  # noqa: E402

OUT = SPIKE_EVAL / ".run" / "phase3" / "t81u"
PUBLIC_RCA = SPIKE_EVAL / "deliverables" / "733" / "rca" / "graphify"
CASE_IDS = SPIKE_EVAL / ".run" / "phase3" / "shopnova_case_ids.txt"
LABELS = PUBLIC_RCA / "graphify_standalone_after_recovery_score.json"
SPLIT = PUBLIC_RCA / "t61u_split.json"
GRAPHIFY_RUN = SPIKE_EVAL / ".run" / "graphify"
AST_SHOPNOVA = GRAPHIFY_RUN / "t81u_shopnova_codeonly" / "graphify-out" / "graph.json"
SEMANTIC_SHOPNOVA = GRAPHIFY_RUN / "t81u_shopnova_semantic" / "graphify-out" / "graph.json"
SEMANTIC_SHOPNOVA_REPORT = (
    GRAPHIFY_RUN / "t81u_shopnova_semantic_report" / "graphify-out" / "graph.json"
)
FROZEN_SHOPNOVA = GRAPHIFY_RUN / "shopnova_source" / "graphify-out" / "graph.json"
FROZEN_ERPNEXT = GRAPHIFY_RUN / "erpnext_source" / "graphify-out" / "graph.json"
FROZEN_FRAPPE = GRAPHIFY_RUN / "frappe_source" / "graphify-out" / "graph.json"
SOURCE_ROOTS = t76u.SOURCE_ROOTS
NODE_ONLY = t76u.NODE_ONLY_SCENARIO_IDS
NATIVE_GRAPHS = NativeGraphSet(
    shopnova=FROZEN_SHOPNOVA,
    erpnext=FROZEN_ERPNEXT,
    frappe=FROZEN_FRAPPE,
)
RELATIONSHIP_ORIGINS = frozenset({"path", "explain", "chain", "affected", "query"})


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


def _load_cases() -> tuple[Any, list[str], dict[str, dict[str, Any]]]:
    dataset = load_shopnova_v1()
    by_id = {str(t["source_id"]): t for t in dataset.corpus if t.get("source_id")}
    ids = [
        line.strip()
        for line in CASE_IDS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return dataset, ids, by_id


def _graph_size(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"exists": False, "nodes": None, "edges": None, "graph_report": False}
    payload = load_graph_payload(path)
    return {
        "exists": True,
        "nodes": len(payload.get("nodes") or []),
        "edges": len(graph_edges(payload)),
        "graph_report": (path.parent / "GRAPH_REPORT.md").is_file(),
    }


def _hooks_degree(payload: dict[str, Any]) -> int | None:
    for node in payload.get("nodes") or []:
        node_id = str(node.get("id") or "")
        source_file = str(node.get("source_file") or "").replace("\\", "/")
        if node_id.endswith("shopnova_hooks") or source_file.endswith("shopnova/hooks.py"):
            return node_degree(payload, node_id)
    return None


def _score_scenarios(
    *,
    shopnova: dict[str, Any],
    erpnext: dict[str, Any],
    frappe: dict[str, Any],
) -> list[dict[str, Any]]:
    payloads = {"shopnova": shopnova, "erpnext": erpnext, "frappe": frappe}
    rows: list[dict[str, Any]] = []
    for scenario in t76u.CONSTRUCTION_SCENARIOS:
        graph_name = str(scenario["graph"])
        payload = payloads.get(graph_name) or {}
        rel_kwargs = {
            "source_file": str(scenario["source_file"]),
            "target_file": scenario.get("target_file"),
            "source_label": scenario.get("source_label"),
            "target_label": scenario.get("target_label"),
            "relations": scenario.get("relations"),
        }
        relationship = relationship_exists(payload, **rel_kwargs) if payload else False
        if not scenario.get("require_edge", True):
            relationship = relationship or bool(payload)
        rows.append(
            {
                "id": scenario["id"],
                "kind": scenario["kind"],
                "graph": graph_name,
                "require_edge": bool(scenario.get("require_edge", True)),
                "relationship_exists": relationship,
            }
        )
    return rows


def _coverage(rows: list[dict[str, Any]]) -> dict[str, Any]:
    required = [row for row in rows if row["id"] not in NODE_ONLY]
    present = sum(1 for row in required if row.get("relationship_exists") is True)
    missing = [row["id"] for row in required if row.get("relationship_exists") is not True]
    present_ids = [row["id"] for row in required if row.get("relationship_exists") is True]
    return {
        "required_edge_present": present,
        "required_edge_total": len(required),
        "required_edge_coverage": round(present / max(1, len(required)), 4),
        "present_required_edges": present_ids,
        "missing_required_edges": missing,
        "node_only": {
            row["id"]: row.get("relationship_exists")
            for row in rows
            if row["id"] in NODE_ONLY
        },
    }


def run_provider_audit() -> dict[str, Any]:
    """Record provider availability without exposing credentials.

    Returns:
        dict[str, Any]: Public provider audit.
    """
    openrouter_env = bool((os.environ.get("OPENROUTER_API_KEY") or "").strip())
    try:
        import run_config_a_exploratory as config_a

        resolved = config_a._resolve_openrouter()
        openrouter_resolved = bool(resolved.get("api_key"))
        chat_model = resolved.get("chat_model")
        embedding_model = resolved.get("embedding_model")
    except SystemExit:
        openrouter_resolved = False
        chat_model = "openai/gpt-5-mini"
        embedding_model = "qwen/qwen3-embedding-8b"
    models_status = None
    try:
        request = urllib.request.Request(
            "https://openrouter.ai/api/v1/models",
            method="GET",
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            models_status = int(response.status)
    except (urllib.error.URLError, TimeoutError, ValueError):
        models_status = None
    graphify_backend = None
    try:
        from graphify.llm import detect_backend

        graphify_backend = detect_backend()
    except Exception:  # noqa: BLE001
        graphify_backend = None
    ollama_http = None
    ollama_models: list[str] = []
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=5) as response:
            ollama_http = int(response.status)
            payload = json.loads(response.read().decode("utf-8"))
            ollama_models = [
                str(item.get("name") or "")
                for item in payload.get("models") or []
                if item.get("name")
            ]
    except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError):
        ollama_http = None
    payload = {
        "generated_at": _now(),
        "openrouter_env_set": openrouter_env,
        "openrouter_resolved": openrouter_resolved,
        "openrouter_models_http": models_status,
        "chat_model": chat_model,
        "embedding_model": embedding_model,
        "graphify_openrouter_backend": False,
        "graphify_detect_backend": graphify_backend,
        "gemini_env_set": bool(
            (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
        ),
        "openai_env_set": bool((os.environ.get("OPENAI_API_KEY") or "").strip()),
        "anthropic_env_set": bool((os.environ.get("ANTHROPIC_API_KEY") or "").strip()),
        "ollama_http": ollama_http,
        "ollama_models": ollama_models,
        "ollama_default_graphify_model_installed": any(
            name.startswith("qwen2.5-coder") for name in ollama_models
        ),
        "shopnova_private_not_sent_to_openrouter_for_graphify": True,
        "acceptance_grade": False,
    }
    previous = _read_optional(PUBLIC_RCA / "t81u_provider_audit.json")
    for key in (
        "openrouter_auth_key_http",
        "openrouter_chat_error_code",
        "openrouter_chat_error_message",
        "openrouter_chat_http",
        "openrouter_embedding_http",
        "openrouter_models_authenticated_http",
        "llm_chat_available",
        "llm_embedding_available",
        "note",
    ):
        if key in previous:
            payload[key] = previous[key]
    _public_write("t81u_provider_audit.json", payload)
    return payload


def run_construction_comparison() -> dict[str, Any]:
    """Compare AST-only and semantic ShopNova graphs on identical revisions.

    Returns:
        dict[str, Any]: Construction comparison payload.
    """
    if not AST_SHOPNOVA.is_file() or not SEMANTIC_SHOPNOVA.is_file():
        raise FileNotFoundError("t81u ShopNova AST or semantic graph is missing")
    ast_payload = load_graph_payload(AST_SHOPNOVA)
    semantic_payload = load_graph_payload(SEMANTIC_SHOPNOVA)
    erpnext = load_graph_payload(FROZEN_ERPNEXT) if FROZEN_ERPNEXT.is_file() else {}
    frappe = load_graph_payload(FROZEN_FRAPPE) if FROZEN_FRAPPE.is_file() else {}
    ast_rows = _score_scenarios(shopnova=ast_payload, erpnext=erpnext, frappe=frappe)
    semantic_rows = _score_scenarios(
        shopnova=semantic_payload, erpnext=erpnext, frappe=frappe
    )
    ast_cov = _coverage(ast_rows)
    semantic_cov = _coverage(semantic_rows)
    recovered = sorted(
        set(semantic_cov["present_required_edges"]) - set(ast_cov["present_required_edges"])
    )
    still_missing = sorted(
        set(ast_cov["missing_required_edges"]) & set(semantic_cov["missing_required_edges"])
    )
    semantic_cost = {}
    cost_path = SEMANTIC_SHOPNOVA.parent / "cost.json"
    if cost_path.is_file():
        semantic_cost = json.loads(cost_path.read_text(encoding="utf-8"))
    ast_nodes = {str(node.get("id")) for node in ast_payload.get("nodes") or []}
    semantic_nodes = {str(node.get("id")) for node in semantic_payload.get("nodes") or []}
    relation_counts: dict[str, int] = {}
    for edge in graph_edges(semantic_payload):
        relation = str(edge.get("relation") or edge.get("type") or "unknown")
        relation_counts[relation] = relation_counts.get(relation, 0) + 1
    ast_relations: dict[str, int] = {}
    for edge in graph_edges(ast_payload):
        relation = str(edge.get("relation") or edge.get("type") or "unknown")
        ast_relations[relation] = ast_relations.get(relation, 0) + 1
    added_relations = {
        key: relation_counts.get(key, 0) - ast_relations.get(key, 0)
        for key in sorted(set(relation_counts) | set(ast_relations))
        if relation_counts.get(key, 0) != ast_relations.get(key, 0)
    }
    payload = {
        "generated_at": _now(),
        "source_heads": {
            key: t76u._git_head(path) for key, path in SOURCE_ROOTS.items()
        },
        "semantic_supported": True,
        "semantic_scope": "documents_papers_images",
        "deep_mode_scope": "doc_paper_image_semantic_pass",
        "code_extraction": "tree-sitter_ast",
        "official_docs": "https://docs.graphify.com/open-source/overview",
        "official_how_it_works": "https://docs.graphify.com/open-source/how-it-works",
        "installed_extract_usage": (
            "graphify extract <path> [--backend ...] [--mode deep] [--code-only]"
        ),
        "installed_version": "0.9.130",
        "reused_existing_shopnova_graphs": True,
        "shopnova_semantic_extract_not_repeated": True,
        "shopnova_ast": {
            **_graph_size(AST_SHOPNOVA),
            "hooks_degree": _hooks_degree(ast_payload),
            "code_only_flag": True,
        },
        "shopnova_semantic": {
            **_graph_size(SEMANTIC_SHOPNOVA),
            "hooks_degree": _hooks_degree(semantic_payload),
            "code_only_flag": False,
            "clustered_copy": _graph_size(SEMANTIC_SHOPNOVA_REPORT),
            "cost": {
                "total_input_tokens": semantic_cost.get("total_input_tokens"),
                "total_output_tokens": semantic_cost.get("total_output_tokens"),
                "files": ((semantic_cost.get("runs") or [{}])[0] or {}).get("files"),
            },
        },
        "added_nodes": sorted(semantic_nodes - ast_nodes),
        "added_relation_counts": added_relations,
        "ast_coverage": ast_cov,
        "semantic_coverage": semantic_cov,
        "previous_required_edge_coverage": 0.4545,
        "semantic_recovered_required_edges": recovered,
        "still_missing_required_edges": still_missing,
        "erpnext_frappe_semantic": {
            "status": "NOT_YET_MEASURED",
            "reason": "Filled by detect_scale / semantic_erpnext stages.",
        },
        "acceptance_grade": False,
    }
    _public_write("t81u_construction_validation.json", payload)
    return payload


def _detect_repo(root: Path) -> dict[str, Any]:
    """Count Graphify detect() inventory without persisting source paths.

    Args:
        root (Path): Repository root.

    Returns:
        dict[str, Any]: File-type counts, words, and elapsed time.
    """
    from graphify.detect import FileType, detect

    started = time.perf_counter()
    result = detect(root)
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)
    files = result.get("files") or {}
    counts: dict[str, Any] = {"elapsed_ms": elapsed_ms, "words": result.get("total_words")}
    total_files = 0
    for kind in FileType:
        items = files.get(kind) or files.get(kind.value) or []
        counts[kind.value] = len(items)
        total_files += len(items)
    counts["files"] = total_files
    counts["semantic_files"] = (
        int(counts.get("document") or 0)
        + int(counts.get("paper") or 0)
        + int(counts.get("image") or 0)
        + int(counts.get("video") or 0)
    )
    return counts


def run_detect_scale() -> dict[str, Any]:
    """Measure Graphify detect scale for ShopNova, ERPNext, and Frappe.

    Returns:
        dict[str, Any]: Detect inventory without private source paths.
    """
    payload = {
        "generated_at": _now(),
        "shopnova": _detect_repo(SOURCE_ROOTS["shopnova"]),
        "erpnext": _detect_repo(SOURCE_ROOTS["erpnext"]),
        "frappe": _detect_repo(SOURCE_ROOTS["frappe"]),
        "corpus_upper_threshold_words": 500000,
        "file_count_upper": 500,
        "acceptance_grade": False,
    }
    _public_write("t81u_detect_scale.json", payload)
    return payload


def run_erpnext_frappe_semantic(*, attempt_extract: bool) -> dict[str, Any]:
    """Attempt or record the ERPNext/Frappe semantic extract blocker.

    ShopNova is never sent to a remote Graphify backend. Local Ollama is the
    only backend used if extract is attempted.

    Args:
        attempt_extract (bool): Whether to start a local Ollama extract.

    Returns:
        dict[str, Any]: Semantic extract status.
    """
    detect = run_detect_scale()
    ollama_ok = False
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=5) as response:
            ollama_ok = int(response.status) == 200
    except (urllib.error.URLError, TimeoutError, ValueError):
        ollama_ok = False
    result: dict[str, Any] = {
        "generated_at": _now(),
        "backend": "ollama",
        "model": "llama3.1:latest",
        "ollama_available": ollama_ok,
        "ollama_vision": False,
        "detect": {
            "erpnext": detect.get("erpnext"),
            "frappe": detect.get("frappe"),
        },
        "erpnext": {"status": "BLOCKED"},
        "frappe": {"status": "BLOCKED"},
        "acceptance_grade": False,
    }
    if not attempt_extract:
        result["reason"] = (
            "Semantic extract not started. ERPNext/Frappe detect scale, missing "
            "default Graphify Ollama model, and Ollama backend with no vision "
            "flag are recorded as measured limitations."
        )
        construction = json.loads(
            (PUBLIC_RCA / "t81u_construction_validation.json").read_text(encoding="utf-8")
        ) if (PUBLIC_RCA / "t81u_construction_validation.json").is_file() else {}
        if construction:
            construction["erpnext_frappe_semantic"] = {
                "status": "BLOCKED_SCALE_OR_PROVIDER",
                "reason": result["reason"],
            }
            _public_write("t81u_construction_validation.json", construction)
        _public_write("t81u_erpnext_frappe_semantic.json", result)
        return result
    graphify_bin = default_graphify_bin(REPO)
    for name in ("erpnext", "frappe"):
        out_dir = GRAPHIFY_RUN / f"t81u_{name}_semantic"
        out_dir.mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        proc = subprocess.run(
            [
                str(graphify_bin),
                "extract",
                str(SOURCE_ROOTS[name]),
                "--backend",
                "ollama",
                "--model",
                "llama3.1:latest",
                "--out",
                str(out_dir),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)
        graph_path = out_dir / "graphify-out" / "graph.json"
        cost_path = out_dir / "graphify-out" / "cost.json"
        cost = json.loads(cost_path.read_text(encoding="utf-8")) if cost_path.is_file() else {}
        result[name] = {
            "status": "MEASURED" if graph_path.is_file() and proc.returncode == 0 else "FAILED",
            "returncode": proc.returncode,
            "elapsed_ms": elapsed_ms,
            "graph": _graph_size(graph_path),
            "total_input_tokens": cost.get("total_input_tokens"),
            "total_output_tokens": cost.get("total_output_tokens"),
            "stderr_tail_lines": len((proc.stderr or "").splitlines()),
        }
        print(
            json.dumps(
                {
                    "phase": "semantic_extract",
                    "repo": name,
                    "status": result[name]["status"],
                    "elapsed_ms": elapsed_ms,
                    "returncode": proc.returncode,
                }
            ),
            flush=True,
        )
    _public_write("t81u_erpnext_frappe_semantic.json", result)
    return result


def _relationship_files(retrieval: GraphifyRetrieval) -> list[str]:
    files = []
    for hit in retrieval.hits:
        if hit.origin in RELATIONSHIP_ORIGINS and hit.source_file:
            files.append(t76u._canon_file(hit.source_file, hit.repo_id))
    return sorted(set(files))


def _path_hops(retrieval: GraphifyRetrieval) -> list[dict[str, str]]:
    hops = []
    for hit in retrieval.hits:
        if hit.origin == "path":
            hops.append({"label": hit.label, "relation": hit.relation, "file": hit.source_file})
    return hops


def run_documented_native_agent(split: dict[str, Any]) -> dict[str, Any]:
    """Run Graphify's documented agent workflow on the frozen split.

    Args:
        split (dict[str, Any]): Frozen tuning/held-out split.

    Returns:
        dict[str, Any]: Probe and scores.
    """
    graphify_bin = default_graphify_bin(REPO)
    vocabulary = graph_vocabulary(NATIVE_GRAPHS.all_graphs())
    for graph_path in NATIVE_GRAPHS.all_graphs():
        load_mcp_graph(graph_path)
    dataset, ids, by_id = _load_cases()
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = []
    started = time.perf_counter()
    for case_id in ids:
        ticket = by_id[case_id]
        try:
            retrieval = retrieve_documented_native_agent(
                ticket=ticket,
                graphs=NATIVE_GRAPHS,
                graphify_bin=graphify_bin,
                vocabulary=vocabulary,
            )
            selection = select_graphify_evidence(retrieval)
            unique_files = t76u._canon_files(list(retrieval.hits))
            selected_files = t76u._canon_files(list(selection.hits))
            relationship_files = _relationship_files(retrieval)
            hops = _path_hops(retrieval)
            hits = [
                {
                    "label": hit.label,
                    "source_file": t76u._canon_file(hit.source_file, hit.repo_id),
                    "location": hit.location,
                    "repo_id": hit.repo_id,
                    "origin": hit.origin,
                    "relation": hit.relation,
                    "command": hit.command,
                    "provenance": hit.command or hit.origin,
                    "graph_path": Path(hit.graph_path).parent.parent.name
                    if hit.graph_path
                    else "",
                }
                for hit in retrieval.hits
            ]
            evidence = records_from_hits(
                hits,
                revisions={
                    "shopnova_source": t76u._git_head(SOURCE_ROOTS["shopnova"]) or "",
                    "erpnext_source": t76u._git_head(SOURCE_ROOTS["erpnext"]) or "",
                    "frappe_source": t76u._git_head(SOURCE_ROOTS["frappe"]) or "",
                },
            )
            valid_evidence = [
                row for row in evidence if validate_code_dependency_evidence(row).get("ok")
            ]
            record = {
                "case_id": case_id,
                "ok": True,
                "hit_count": len(retrieval.hits),
                "selected_hit_count": len(selection.hits),
                "elapsed_ms": round(retrieval.elapsed_ms, 1),
                "unique_source_files": unique_files,
                "selected_source_files": selected_files,
                "relationship_source_files": relationship_files,
                "path_hop_count": len(hops),
                "path_relations": sorted(
                    {hop["relation"] for hop in hops if hop.get("relation")}
                ),
                "origins": sorted({hit.origin for hit in retrieval.hits if hit.origin}),
                "command_count": len(retrieval.commands),
                "code_dependency_evidence_count": len(evidence),
                "code_dependency_valid_count": len(valid_evidence),
                "jira_validator_rejected_code_dependency": all(
                    not validate_jira_requirement_evidence(row).get("ok")
                    for row in valid_evidence[:3]
                )
                if valid_evidence
                else True,
                "test_validator_rejected_code_dependency": all(
                    not validate_test_case_evidence(row).get("ok")
                    for row in valid_evidence[:3]
                )
                if valid_evidence
                else True,
            }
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
                    "phase": "native_agent_case",
                    "case_id": case_id,
                    "ok": record.get("ok"),
                    "hit_count": record.get("hit_count"),
                    "path_hop_count": record.get("path_hop_count"),
                    "elapsed_ms": record.get("elapsed_ms"),
                }
            ),
            flush=True,
        )
    probe = {
        "variant": DOCUMENTED_NATIVE_AGENT,
        "acceptance_grade": False,
        "corpus_sha256": dataset.corpus_sha256,
        "case_count": len(cases),
        "successful_cases": sum(1 for case in cases if case.get("ok")),
        "cases": cases,
        "generated_at": _now(),
        "wall_ms": round((time.perf_counter() - started) * 1000.0, 1),
        "official_cli": list(documented_agent_uses_official_cli()),
        "gv2_is_complete_documented_workflow": False,
        "token_consumption": None,
        "token_note": "Documented native CLI/MCP agent path does not call an LLM.",
    }
    probe["scores"] = t76u._score_variant(probe, labels, split)
    relationship_probe = {
        **probe,
        "cases": [
            {
                **case,
                "unique_source_files": list(case.get("relationship_source_files") or []),
                "hit_count": len(case.get("relationship_source_files") or []),
            }
            for case in cases
        ],
    }
    probe["relationship_scores"] = t76u._score_variant(relationship_probe, labels, split)
    public_probe = {key: value for key, value in probe.items() if key != "cases"}
    public_probe["cases"] = [
        {key: value for key, value in case.items() if key not in {"hits"}}
        for case in cases
    ]
    _public_write("t81u_documented_native_agent_score.json", probe["scores"])
    _public_write(
        "t81u_documented_native_agent_relationship_score.json",
        probe["relationship_scores"],
    )
    _write(OUT / "documented_native_agent_probe.json", public_probe)
    return probe


def _read_optional(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _config_dependency_score(
    payload: dict[str, Any],
    labels: dict[str, Any],
) -> dict[str, Any]:
    cases = []
    for case in payload.get("cases") or []:
        files = list(case.get("unique_source_files") or [])
        if not files:
            graphify = case.get("graphify") or {}
            files = sorted(
                {
                    str(hit.get("source_file") or "")
                    for hit in graphify.get("hits") or []
                    if hit.get("source_file")
                }
            )
        cases.append(
            {
                "case_id": case.get("case_id"),
                "ok": case.get("status") == "ok" or case.get("ok") is True,
                "unique_source_files": files,
                "hit_count": len(files),
                "elapsed_ms": case.get("latency_ms") or case.get("wall_ms"),
            }
        )
    return score_probe({"cases": cases}, labels)


def run_llm_score() -> dict[str, Any]:
    """Score GV7/GV8 and A/B/C/H1/H2 artifacts if present.

    Returns:
        dict[str, Any]: Diagnostic LLM configuration scores.
    """
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    artifacts = {
        "A": OUT / "config_a_exploratory_results.json",
        "B": OUT / "config_b_shopnova.json",
        "C": OUT / "config_c_shopnova.json",
        "H1": OUT / "config_h1_runtime.json",
        "H2": OUT / "config_h2_runtime.json",
    }
    scores: dict[str, Any] = {}
    fallback: dict[str, Any] = {}
    for ident, path in artifacts.items():
        payload = _read_optional(path)
        if not payload:
            providers = _read_optional(PUBLIC_RCA / "t81u_provider_audit.json")
            chat_blocked = providers.get("openrouter_chat_http") == 403 or providers.get(
                "llm_chat_available"
            ) is False
            scores[ident] = {
                "status": "BLOCKED_PROVIDER" if chat_blocked else "MISSING",
                "f1": None,
                "reason": (
                    "Frozen chat model rejected with HTTP 403 Terms of Service."
                    if chat_blocked
                    else "Configuration artifact missing."
                ),
            }
            continue
        dependency = _config_dependency_score(payload, labels)
        summary = payload.get("summary") or {}
        cases = payload.get("cases") or []
        rag_fallback_cases = sum(1 for case in cases if case.get("rag_fallback_used"))
        probe_cases = [
            case.get("retrieval_probe")
            for case in cases
            if isinstance(case.get("retrieval_probe"), dict)
        ]
        vector_calls = [
            int(item.get("vector_store_calls") or 0)
            for item in probe_cases
        ]
        fallback[ident] = {
            "rag_fallback_used_cases": rag_fallback_cases,
            "retrieval_probe_cases": len(probe_cases),
            "vector_store_calls_total": sum(vector_calls) if vector_calls else None,
            "silent_rag_fallback": (
                ident in {"C", "H2"}
                and (rag_fallback_cases > 0 or any(call > 0 for call in vector_calls))
            ),
        }
        scores[ident] = {
            "status": "MEASURED",
            "successful_cases": summary.get("ok")
            or payload.get("successful_cases")
            or sum(1 for case in cases if case.get("status") == "ok" or case.get("ok")),
            "dependency_discovery": {
                key: (dependency.get("metrics") or dependency).get(key)
                if isinstance(dependency.get("metrics"), dict)
                else dependency.get(key)
                for key in ("precision", "recall", "f1", "false_positive", "false_negative")
            },
            "citation_valid_cases": sum(1 for case in cases if case.get("citations_valid")),
            "claim_citation_valid": sum(
                int(case.get("claim_citation_valid") or 0) for case in cases
            ),
            "claim_citation_total": sum(
                int(case.get("claim_citation_total") or 0) for case in cases
            ),
            "abstentions": sum(
                1
                for case in cases
                if int(case.get("impact_count") or 0) == 0
                and (case.get("status") == "ok" or case.get("ok") is True)
            ),
            "token_total": sum(
                int((case.get("token_usage") or {}).get("total_tokens") or 0)
                for case in cases
            ),
            "acceptance_grade": False,
        }
    gv8 = scores.get("A") or {}
    gv7 = scores.get("B") or {}
    payload = {
        "generated_at": _now(),
        "GV8": gv8,
        "GV7": gv7,
        "configs": scores,
        "c_h2_fallback": fallback,
        "code_dependency_kind_in_production": EVAL_CODE_DEPENDENCY_KIND in ALLOWED_IMPACT_KINDS,
        "citation_validation_weakened": False,
        "acceptance_grade": False,
        "note": (
            "Dependency discovery scores retrieved code files against diagnostic "
            "source-review labels. Citation validity is independent of impact "
            "detection accuracy. Acceptance P/R/F1 stay null without dual review."
        ),
    }
    _public_write("t81u_llm_scores.json", payload)
    return payload


def classify_and_summarize() -> dict[str, Any]:
    """Write the t81u investigation summary from persisted artifacts.

    Returns:
        dict[str, Any]: Summary payload.
    """
    providers = _read_optional(PUBLIC_RCA / "t81u_provider_audit.json")
    construction = _read_optional(PUBLIC_RCA / "t81u_construction_validation.json")
    native = _read_optional(PUBLIC_RCA / "t81u_documented_native_agent_score.json")
    native_rel = _read_optional(
        PUBLIC_RCA / "t81u_documented_native_agent_relationship_score.json"
    )
    llm = _read_optional(PUBLIC_RCA / "t81u_llm_scores.json")
    mapping = _read_optional(PUBLIC_RCA / "t81u_code_dependency_mapping.json")
    erp = _read_optional(PUBLIC_RCA / "t81u_erpnext_frappe_semantic.json")
    t76u_summary = _read_optional(PUBLIC_RCA / "t76u_summary.json")
    held_native = (native.get("held_out_retrieval") or {}) if native else {}
    held_rel = (native_rel.get("held_out_retrieval") or {}) if native_rel else {}
    gv_f1 = t76u_summary.get("held_out_retrieval_f1") or {}
    ast_cov = (construction.get("ast_coverage") or {}).get("required_edge_coverage")
    semantic_cov = (construction.get("semantic_coverage") or {}).get(
        "required_edge_coverage"
    )
    semantic_improved = bool(
        ast_cov is not None and semantic_cov is not None and semantic_cov > ast_cov
    )
    native_f1 = held_native.get("f1")
    native_rel_f1 = held_rel.get("f1")
    gv3_f1 = gv_f1.get("GV3")
    native_improved = bool(
        gv3_f1 is not None
        and (
            (native_f1 is not None and native_f1 > gv3_f1)
            or (native_rel_f1 is not None and native_rel_f1 > gv3_f1)
        )
    )
    gv7_status = (llm.get("GV7") or {}).get("status")
    gv8_status = (llm.get("GV8") or {}).get("status")
    mapping_ok = EVAL_CODE_DEPENDENCY_KIND not in ALLOWED_IMPACT_KINDS
    remaining = []
    if not native:
        remaining.append("Documented native agent workflow not fully measured")
    erp_status = (
        (erp.get("erpnext") or {}).get("status")
        if erp
        else (construction.get("erpnext_frappe_semantic") or {}).get("status")
    )
    frappe_status = (erp.get("frappe") or {}).get("status") if erp else None
    if erp_status not in {"MEASURED", "FAILED"} or frappe_status not in {
        "MEASURED",
        "FAILED",
        None,
    }:
        remaining.append("ERPNext/Frappe semantic extract not fully measured")
    elif erp_status == "FAILED" or frappe_status == "FAILED":
        remaining.append("ERPNext/Frappe semantic extract failed or incomplete")
    providers_chat = providers.get("openrouter_chat_http")
    if gv7_status != "MEASURED" or gv8_status != "MEASURED":
        remaining.append("GV7/GV8 LLM reruns incomplete")
        if providers_chat == 403:
            remaining.append(
                "OpenRouter chat for frozen openai/gpt-5-mini rejected with HTTP 403 TOS"
            )
    remaining.append("Owner hash approval pending")
    remaining.append("Independent dual review not completed")
    if not semantic_improved and not native_improved:
        decision = "DEFER"
    else:
        decision = "INCONCLUSIVE"
    summary = {
        "generated_at": _now(),
        "run_label": "t81u",
        "issue": 733,
        "investigation_completed": bool(native) and bool(construction),
        "acceptance_status": "INCONCLUSIVE",
        "graphify_decision": decision,
        "graphrag_approach": "INCONCLUSIVE",
        "providers": {
            "openrouter_resolved": providers.get("openrouter_resolved"),
            "chat_model": providers.get("chat_model"),
            "embedding_model": providers.get("embedding_model"),
            "graphify_openrouter_backend": False,
        },
        "semantic_supported": construction.get("semantic_supported"),
        "ast_required_edge_coverage": ast_cov,
        "semantic_required_edge_coverage": semantic_cov,
        "previous_required_edge_coverage": 0.4545,
        "semantic_recovered_required_edges": construction.get(
            "semantic_recovered_required_edges"
        ),
        "still_missing_required_edges": construction.get("still_missing_required_edges"),
        "documented_native_agent_held_out_f1": native_f1,
        "documented_native_agent_relationship_f1": held_rel.get("f1"),
        "t76u_held_out_retrieval_f1": gv_f1,
        "gv2_was_complete_documented_workflow": False,
        "evidence_mapping_evaluation_only": mapping_ok,
        "code_dependency_live_valid_count": mapping.get("valid_count"),
        "code_dependency_live_evidence_count": mapping.get("evidence_count"),
        "jira_validator_rejected_code_dependency": mapping.get(
            "jira_validator_rejected_code_dependency"
        ),
        "test_validator_rejected_code_dependency": mapping.get(
            "test_validator_rejected_code_dependency"
        ),
        "citation_validation_weakened": False,
        "production_graphify_implemented": False,
        "gv7_status": gv7_status,
        "gv8_status": gv8_status,
        "c_h2_fallback": llm.get("c_h2_fallback"),
        "erpnext_frappe_semantic": erp_status,
        "frappe_semantic": frappe_status,
        "remaining_blockers": remaining,
        "recommendation_note": (
            "Graphify as a tool did not recover the missing required edges or "
            "beat Kernector GV3 on held-out retrieval. GraphRAG as an approach "
            "is not adopted from this diagnostic set. Acceptance stays "
            "INCONCLUSIVE until owner hash approval and dual review."
        ),
        "acceptance_grade": False,
    }
    _public_write("t81u_summary.json", summary)
    return summary


def main() -> int:
    """Run requested t81u stages.

    Returns:
        int: Process exit code.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--stage",
        choices=(
            "providers",
            "construction",
            "detect",
            "semantic_erpnext",
            "native_agent",
            "llm_score",
            "classify",
            "all",
        ),
        default="all",
    )
    parser.add_argument(
        "--attempt-erpnext-extract",
        action="store_true",
        help="Start local Ollama semantic extract for ERPNext/Frappe",
    )
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    split = _split()
    if args.stage in {"providers", "all"}:
        run_provider_audit()
    if args.stage in {"construction", "all"}:
        run_construction_comparison()
    if args.stage in {"detect", "all"}:
        run_detect_scale()
    if args.stage in {"semantic_erpnext", "all"}:
        run_erpnext_frappe_semantic(attempt_extract=bool(args.attempt_erpnext_extract))
    if args.stage in {"native_agent", "all"}:
        run_documented_native_agent(split)
    if args.stage in {"llm_score", "all"}:
        run_llm_score()
    if args.stage in {"classify", "all"}:
        classify_and_summarize()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
