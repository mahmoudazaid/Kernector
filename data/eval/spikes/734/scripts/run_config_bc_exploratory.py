#!/usr/bin/env python3
"""Config B/C exploratory ShopNova evaluation — real Graphify CLI + AskKnowledge.

Reuses the existing 589-doc Config A workspace. Does not reindex. Evaluation-only.
Acceptance metrics stay null. Config C does not silently fall back to RAG.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import traceback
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
from application.contracts import AskRequest  # noqa: E402
from application.project.assemble_context import AssembleProjectContextRequest  # noqa: E402
from composition.container import build_ask_knowledge  # noqa: E402
from composition.project.assemble import build_assemble_project_context  # noqa: E402
from composition.relationship.container import (  # noqa: E402
    build_list_artifact_relationships,
)
from contracts.dataset import load_shopnova_v1  # noqa: E402
from contracts.evaluation_modes import EvaluationMode, tag_result  # noqa: E402
from contracts.outcomes import classify_case_outcome, summarize_outcomes  # noqa: E402
from infrastructure.config import load_settings  # noqa: E402
from poc.config_b.runner import ConfigBRunnerError, run_config_b_case  # noqa: E402
from poc.config_c.runner import ConfigCRunnerError, run_config_c_case  # noqa: E402
from poc.eval_context import EvalRunContext  # noqa: E402
from poc.graphify_cli import (  # noqa: E402
    build_graphify_query,
    default_graphify_bin,
    require_graphify_runtime,
)
from poc.prompts import IMPACT_PROMPT_KEY, Spike734PromptRepository, impact_prompt_content_hash  # noqa: E402

GRAPH_PATHS = (
    SPIKE_EVAL / ".run" / "graphify" / "shopnova_source" / "graphify-out" / "graph.json",
    SPIKE_EVAL / ".run" / "graphify" / "erpnext_source" / "graphify-out" / "graph.json",
    SPIKE_EVAL / ".run" / "graphify" / "frappe_source" / "graphify-out" / "graph.json",
)
DEFAULT_WORKSPACE = SPIKE_EVAL / ".run" / "phase3" / "config_a_workspace"
DEFAULT_CASE_IDS = SPIKE_EVAL / ".run" / "phase3" / "shopnova_case_ids.txt"


def _graphify_query(ticket: dict[str, Any]) -> str:
    return build_graphify_query(ticket)


def _pins(config: str, dataset_sha256: str, chat_model: str) -> dict[str, Any]:
    pins = config_a._build_pins(dataset_sha256=dataset_sha256, chat_model=chat_model)
    pins["config"] = config
    pins["adapter_version"] = f"0.1.0-{config.lower()}"
    pins["prompt_content_hashes"] = {IMPACT_PROMPT_KEY: impact_prompt_content_hash()}
    pins["cluster_key"] = f"shopnova-config-{config.lower()}-exploratory"
    return pins


def _serialize_retrieval_probe(probe: Any) -> dict[str, Any] | None:
    """Return evaluation-only Config C isolation counters.

    Args:
        probe (Any): RetrievalProbe or mapping, if present.

    Returns:
        dict[str, Any] | None: Probe counters, or None when absent.
    """
    if probe is None:
        return None
    if isinstance(probe, dict):
        return {
            "retriever_class": probe.get("retriever_class"),
            "vector_store_calls": probe.get("vector_store_calls"),
            "embedder_calls": probe.get("embedder_calls"),
            "rewriter_calls": probe.get("rewriter_calls"),
            "chat_calls": probe.get("chat_calls"),
            "generation_hit_count": len(probe.get("generation_hit_ids") or []),
        }
    return {
        "retriever_class": getattr(probe, "retriever_class", ""),
        "vector_store_calls": getattr(probe, "vector_store_calls", None),
        "embedder_calls": getattr(probe, "embedder_calls", None),
        "rewriter_calls": getattr(probe, "rewriter_calls", None),
        "chat_calls": getattr(probe, "chat_calls", None),
        "generation_hit_count": len(getattr(probe, "generation_hit_ids", []) or []),
    }


def _graphify_provenance(result: Any) -> dict[str, Any]:
    retrieval = getattr(result, "graphify", None)
    if retrieval is None:
        return {"hit_count": 0, "hits": [], "elapsed_ms": None, "graphs": []}
    return {
        "hit_count": len(retrieval.hits),
        "elapsed_ms": round(retrieval.elapsed_ms, 1),
        "query": retrieval.query,
        "graphs": sorted({Path(hit.graph_path).parent.parent.name for hit in retrieval.hits}),
        "stored_hit_count": len(retrieval.hits),
        "hits": [
            {
                "label": hit.label,
                "source_file": hit.source_file,
                "location": hit.location,
                "graph": Path(hit.graph_path).parent.parent.name,
                "evidence_id": getattr(hit, "evidence_id", ""),
                "origin": getattr(hit, "origin", ""),
                "command": getattr(hit, "command", ""),
                "relation": getattr(hit, "relation", ""),
                "is_seed": bool(getattr(hit, "is_seed", False)),
                "bfs_index": int(getattr(hit, "bfs_index", 0) or 0),
                "repo_id": getattr(hit, "repo_id", ""),
            }
            for hit in retrieval.hits
        ],
    }


def _setup_workspace() -> tuple[Any, Any, Any, Any, Any, dict[str, str], Any]:
    openrouter = config_a._resolve_openrouter()
    config_a.install_deepseek_eval_inference(openrouter["chat_model"])
    master_key_b64 = (
        os.environ.get("WORKSPACE_CREDENTIAL_MASTER_KEY")
        or config_a._parse_commented_env(REPO / ".env").get("WORKSPACE_CREDENTIAL_MASTER_KEY")
        or ""
    ).strip()
    key_version = (
        os.environ.get("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION")
        or config_a._parse_commented_env(REPO / ".env").get(
            "WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION"
        )
        or "1"
    ).strip()
    if not master_key_b64:
        raise SystemExit("WORKSPACE_CREDENTIAL_MASTER_KEY required")
    master_key = base64.b64decode(master_key_b64, validate=True)
    workspace = DEFAULT_WORKSPACE
    if not (workspace / "catalog.sqlite").is_file():
        raise SystemExit(f"indexed workspace missing: {workspace}")
    config_a._isolate_env(
        workspace, master_key_b64=master_key_b64, key_version=key_version
    )
    settings = load_settings()
    config_a._seed_system_ai(
        Path(os.environ["DOCUMENT_CATALOG_SQL_PATH"]),
        api_key=openrouter["api_key"],
        chat_model=openrouter["chat_model"],
        embedding_model=openrouter["embedding_model"],
        base_url=openrouter["base_url"],
        master_key=master_key,
    )
    settings = load_settings()
    project, caller = config_a._provision_project(
        settings, workspace_id=config_a.WORKSPACE_ID
    )
    assemble = build_assemble_project_context(
        settings, workspace_id=config_a.WORKSPACE_ID
    )
    list_rels = build_list_artifact_relationships(
        settings, workspace_id=config_a.WORKSPACE_ID
    )
    ask = build_ask_knowledge(
        settings,
        prompt_repository=Spike734PromptRepository(),
        workspace_id=config_a.WORKSPACE_ID,
    )
    return settings, project, caller, assemble, list_rels, openrouter, ask


def run(args: argparse.Namespace) -> int:
    configs = [item.strip().upper() for item in args.configs]
    unknown = [item for item in configs if item not in {"B", "C"}]
    if unknown:
        raise SystemExit(f"unsupported configs: {unknown}")

    graphify_bin = default_graphify_bin(REPO)
    require_graphify_runtime(graphify_bin=graphify_bin, graph_paths=list(GRAPH_PATHS))

    dataset = load_shopnova_v1()
    by_id = {str(t["source_id"]): t for t in dataset.corpus if t.get("source_id")}
    case_ids = list(args.case_ids or [])
    if not case_ids:
        case_ids = [
            line.strip()
            for line in Path(args.case_ids_file).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    _, project, caller, assemble, list_rels, openrouter, ask = _setup_workspace()
    identity = config_a._identity_map_for_corpus(by_id)
    indexed = frozenset(by_id)

    def _assemble(req: AssembleProjectContextRequest, _a=assemble):
        return _a.execute(req)

    def _list_relationships(project_id: str, key: str, filters=None, _l=list_rels):
        try:
            return _l.execute(project_id, key, filters=filters)
        except Exception:
            return ()

    all_payloads: dict[str, Any] = {}
    for config in configs:
        pins = _pins(config, dataset.corpus_sha256, openrouter["chat_model"])
        case_results: list[dict[str, Any]] = []
        for case_id in case_ids:
            ticket = by_id[case_id]
            cutoff = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            snapshot = config_a._planning_snapshot(ticket, evidence_cutoff_at=cutoff)
            citation_ctx = config_a._citation_context_for_case(
                workspace_id=config_a.WORKSPACE_ID,
                project_id=project.project_id,
                evidence_cutoff_at=cutoff,
                ticket=ticket,
                by_id=by_id,
                identity=identity,
                indexed_source_ids=indexed,
            )
            ctx = EvalRunContext(
                workspace_id=config_a.WORKSPACE_ID,
                project_id=project.project_id,
                caller=caller,
                evidence_cutoff_at=cutoff,
                case_id=case_id,
                source_id=case_id,
                query=f"Planning-time change impact for {case_id}",
                pins=pins,
                index_root=str(DEFAULT_WORKSPACE),
                shopnova_eval_authorized=True,
            )
            record: dict[str, Any] = {
                "case_id": case_id,
                "source_type": ticket.get("source_type"),
                "title": ticket.get("title"),
                "graphify_query": _graphify_query(ticket),
            }
            started = time.perf_counter()
            try:
                if config == "B":
                    result = run_config_b_case(
                        ctx,
                        planning_snapshot=snapshot,
                        assemble_fn=_assemble,
                        list_relationships_fn=_list_relationships,
                        ask=ask,
                        ask_request_factory=AskRequest,
                        citation_context=citation_ctx,
                        graph_paths=list(GRAPH_PATHS),
                        graphify_bin=graphify_bin,
                        graphify_query=record["graphify_query"],
                        shopnova_content=True,
                    )
                else:
                    result = run_config_c_case(
                        ctx,
                        planning_snapshot=snapshot,
                        ask=ask,
                        ask_request_factory=AskRequest,
                        citation_context=citation_ctx,
                        graph_paths=list(GRAPH_PATHS),
                        graphify_bin=graphify_bin,
                        graphify_query=record["graphify_query"],
                        shopnova_content=True,
                    )
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                prediction = result.prediction
                impacts = prediction.get("impacts") or []
                ask_meta = config_a._serialize_ask_run(result.ask_run)
                record.update(
                    {
                        "status": "ok",
                        "citations_valid": result.citations_valid,
                        "citation_error": result.citation_error,
                        "claim_citation_valid": result.claim_citation_valid,
                        "claim_citation_total": result.claim_citation_total,
                        "query_truncated": result.query_truncated,
                        "prediction": prediction,
                        "impact_count": len(impacts),
                        "abstained_dimensions": prediction.get("abstained_dimensions"),
                        "product_gaps": prediction.get("product_gaps"),
                        "ask_run": ask_meta,
                        "latency_ms": (ask_meta or {}).get("latency_ms") or elapsed_ms,
                        "wall_ms": elapsed_ms,
                        "token_usage": (ask_meta or {}).get("usage"),
                        "model": (ask_meta or {}).get("model"),
                        "graphify": _graphify_provenance(result),
                        "rag_fallback_used": getattr(result, "rag_fallback_used", False),
                        "retrieval_probe": _serialize_retrieval_probe(
                            getattr(result, "retrieval_probe", None)
                        ),
                    }
                )
            except (ConfigBRunnerError, ConfigCRunnerError) as exc:
                record.update(
                    {
                        "status": "runner_error",
                        "error": str(exc),
                        "execution_failure": True,
                        "wall_ms": int((time.perf_counter() - started) * 1000),
                    }
                )
            except Exception as exc:
                record.update(
                    {
                        "status": "execution_failure",
                        "error": f"{type(exc).__name__}: {exc}",
                        "traceback": traceback.format_exc(limit=8),
                        "execution_failure": True,
                        "wall_ms": int((time.perf_counter() - started) * 1000),
                    }
                )
            record["outcome"] = classify_case_outcome(record)
            case_results.append(record)
            print(
                json.dumps(
                    {
                        "phase": "case",
                        "config": config,
                        "case_id": case_id,
                        "status": record["status"],
                        "impact_count": record.get("impact_count"),
                        "graphify_hits": (record.get("graphify") or {}).get("hit_count"),
                        "citations_valid": record.get("citations_valid"),
                        "rag_fallback_used": record.get("rag_fallback_used"),
                        "error": record.get("error"),
                    }
                ),
                flush=True,
            )

        envelope = tag_result(
            mode=EvaluationMode.EXPLORATORY,
            measured=True,
            metrics={"precision": None, "recall": None, "f1": None},
        )
        payload = {
            **envelope,
            "config": config,
            "label": "exploratory_graphify_askknowledge_not_acceptance",
            "workspace_reused": True,
            "indexed_documents": 589,
            "dataset": {
                "corpus_sha256": dataset.corpus_sha256,
                "item_count": len(dataset.corpus),
                "integrity_status": dataset.integrity_status,
                "is_private": False,
            },
            "providers": {
                "chat_provider": "openrouter",
                "chat_model": openrouter["chat_model"],
            },
            "graphs": [path.parent.parent.name for path in GRAPH_PATHS],
            "pins": pins,
            "cases": case_results,
            "summary": {
                **summarize_outcomes(case_results),
                "ok": sum(1 for c in case_results if c.get("status") == "ok"),
                "execution_failures": sum(
                    1 for c in case_results if c.get("execution_failure")
                ),
                "mean_graphify_hits": (
                    round(
                        sum(
                            (c.get("graphify") or {}).get("hit_count") or 0
                            for c in case_results
                            if c.get("status") == "ok"
                        )
                        / max(1, sum(1 for c in case_results if c.get("status") == "ok")),
                        3,
                    )
                ),
                "cases_with_graphify_hits": sum(
                    1
                    for c in case_results
                    if ((c.get("graphify") or {}).get("hit_count") or 0) > 0
                ),
                "c_abstain_no_hits": sum(
                    1
                    for c in case_results
                    if "graphify_no_hits" in (c.get("product_gaps") or [])
                ),
                "rag_fallback_used_cases": sum(
                    1 for c in case_results if c.get("rag_fallback_used")
                ),
            },
            "precision": None,
            "recall": None,
            "f1": None,
            "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        out = Path(args.output_dir) / f"config_{config.lower()}_shopnova.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(config_a._json_safe(payload), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(json.dumps({"phase": "config_done", "config": config, "output": str(out), "summary": payload["summary"]}), flush=True)
        all_payloads[config] = str(out)

    failures = 0
    return 0 if failures == 0 else 2


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Config B/C exploratory ShopNova cases")
    parser.add_argument("--configs", nargs="+", default=["B", "C"])
    parser.add_argument("--case-ids", nargs="+", default=None)
    parser.add_argument("--case-ids-file", default=str(DEFAULT_CASE_IDS))
    parser.add_argument(
        "--output-dir",
        default=str(SPIKE_EVAL / ".run" / "phase3"),
    )
    raise SystemExit(run(parser.parse_args()))


if __name__ == "__main__":
    main()
