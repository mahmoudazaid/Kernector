#!/usr/bin/env python3
"""Config D/E/H runtime execution for #733.

Uses genuine OpenAPI revision pairs when present. ShopNova currently has no
same-contract pairs; pets fixture pairs are labeled runtime_not_dataset.
Private AWX/ZABBIX specs are distinct APIs and are not treated as a pair.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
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
from infrastructure.config import load_settings  # noqa: E402
from poc.config_d.runner import ConfigDRunnerError, run_config_d_case  # noqa: E402
from poc.config_d.runtime import require_oasdiff_runtime  # noqa: E402
from poc.config_e.runner import ConfigERunnerError, run_config_e_case  # noqa: E402
from poc.config_h.runner import ConfigHRunnerError, run_config_h1_case, run_config_h2_case  # noqa: E402
from poc.eval_context import EvalRunContext  # noqa: E402
from poc.graphify_cli import (
    build_graphify_query,
    default_graphify_bin,
    require_graphify_runtime,
)  # noqa: E402
from poc.prompts import IMPACT_PROMPT_KEY, Spike734PromptRepository, impact_prompt_content_hash  # noqa: E402

BASELINE = b'{"openapi":"3.0.0","info":{"title":"pets","version":"1.0.0"},"paths":{}}'
CANDIDATE = (
    b'{"openapi":"3.0.0","info":{"title":"pets","version":"1.1.0"},'
    b'"paths":{"/pets":{"get":{"responses":{"200":{"description":"ok"}}}}}}'
)
GRAPH_PATHS = (
    SPIKE_EVAL / ".run" / "graphify" / "shopnova_source" / "graphify-out" / "graph.json",
    SPIKE_EVAL / ".run" / "graphify" / "erpnext_source" / "graphify-out" / "graph.json",
    SPIKE_EVAL / ".run" / "graphify" / "frappe_source" / "graphify-out" / "graph.json",
)
WORKSPACE = SPIKE_EVAL / ".run" / "phase3" / "config_a_workspace"
OUTPUT_DIR = SPIKE_EVAL / ".run" / "phase3"


def _d_pins(dataset_sha256: str) -> dict[str, Any]:
    pins = config_a._build_pins(dataset_sha256=dataset_sha256, chat_model="none")
    pins["config"] = "D"
    pins["adapter_version"] = "0.1.0-d"
    pins["model_id"] = "none"
    pins["model_version"] = "none"
    pins["prompt_content_hashes"] = {}
    return pins


def _pins(config: str, dataset_sha256: str, chat_model: str) -> dict[str, Any]:
    pins = config_a._build_pins(dataset_sha256=dataset_sha256, chat_model=chat_model)
    pins["config"] = config
    pins["adapter_version"] = f"0.1.0-{config.lower()}"
    pins["prompt_content_hashes"] = {IMPACT_PROMPT_KEY: impact_prompt_content_hash()}
    return pins


def _graphify_query(ticket: dict[str, Any]) -> str:
    return build_graphify_query(ticket)


def _setup() -> tuple[Any, Any, Any, Any, dict[str, str], Any]:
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
    config_a._isolate_env(WORKSPACE, master_key_b64=master_key_b64, key_version=key_version)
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
    assemble = build_assemble_project_context(settings, workspace_id=config_a.WORKSPACE_ID)
    list_rels = build_list_artifact_relationships(
        settings, workspace_id=config_a.WORKSPACE_ID
    )
    ask = build_ask_knowledge(
        settings,
        prompt_repository=Spike734PromptRepository(),
        workspace_id=config_a.WORKSPACE_ID,
    )
    return project, caller, assemble, list_rels, openrouter, ask


def run_d(dataset_sha256: str) -> dict[str, Any]:
    require_oasdiff_runtime()
    started = time.perf_counter()
    result = run_config_d_case(
        case_id="runtime-pets",
        pins=_d_pins(dataset_sha256),
        contract_id="pets",
        baseline_bytes=BASELINE,
        candidate_bytes=CANDIDATE,
        evaluation_mode="exploratory",
    )
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    evidence = result.contract_evidence
    payload = {
        "config": "D",
        "measured": True,
        "acceptance_grade": False,
        "label": "runtime_verification_not_dataset_benchmark",
        "shopnova_applicable_pairs": 0,
        "private_applicable_pairs": 0,
        "finding_count": evidence.get("finding_count"),
        "change_ids": evidence.get("change_ids"),
        "availability": evidence.get("availability"),
        "baseline_revision_id": evidence.get("baseline_revision_id"),
        "candidate_revision_id": evidence.get("candidate_revision_id"),
        "elapsed_ms": elapsed_ms,
        "successful_cases": 1,
        "sample_size": 1,
        "status": "exploratory_runtime_verification",
        "precision": None,
        "recall": None,
        "f1": None,
        "blockers": [
            "ShopNova corpus has 0 same-contract OpenAPI revision pairs",
            "Private corpus AWX.yaml and ZABBIX.yaml are distinct APIs, not a revision pair",
        ],
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    path = OUTPUT_DIR / "config_d_runtime.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"phase": "d_done", "output": str(path), "finding_count": payload["finding_count"]}), flush=True)
    return payload


def run_hybrid(config: str, case_ids: list[str]) -> dict[str, Any]:
    require_oasdiff_runtime()
    graphify_bin = default_graphify_bin(REPO)
    if config in {"H1", "H2"}:
        require_graphify_runtime(graphify_bin=graphify_bin, graph_paths=list(GRAPH_PATHS))
    dataset = load_shopnova_v1()
    by_id = {str(t["source_id"]): t for t in dataset.corpus if t.get("source_id")}
    project, caller, assemble, list_rels, openrouter, ask = _setup()
    identity = config_a._identity_map_for_corpus(by_id)
    indexed = frozenset(by_id)
    pins = _pins(config, dataset.corpus_sha256, openrouter["chat_model"])
    d_pins = _d_pins(dataset.corpus_sha256)

    def _assemble(req: AssembleProjectContextRequest, _a=assemble):
        return _a.execute(req)

    def _list_relationships(project_id: str, key: str, filters=None, _l=list_rels):
        try:
            return _l.execute(project_id, key, filters=filters)
        except Exception:
            return ()

    cases = []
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
            index_root=str(WORKSPACE),
            shopnova_eval_authorized=True,
        )
        started = time.perf_counter()
        record: dict[str, Any] = {"case_id": case_id}
        try:
            kwargs = dict(
                planning_snapshot=snapshot,
                contract_id="pets",
                baseline_bytes=BASELINE,
                candidate_bytes=CANDIDATE,
                d_pins=d_pins,
                assemble_fn=_assemble,
                list_relationships_fn=_list_relationships,
                ask=ask,
                ask_request_factory=AskRequest,
                citation_context=citation_ctx,
                shopnova_content=True,
                evaluation_mode="exploratory",
            )
            if config == "E":
                result = run_config_e_case(ctx, **kwargs)
                evidence = result.contract_evidence
                pred = result.prediction
                impacts = list(getattr(pred, "impacts", None) or (pred.get("impacts") if isinstance(pred, dict) else []) or [])
                record.update(
                    {
                        "ok": True,
                        "citations_valid": result.citations_valid,
                        "impact_count": len(impacts),
                        "finding_count": evidence.get("finding_count"),
                        "change_ids": evidence.get("change_ids"),
                        "baseline_revision_id": evidence.get("baseline_revision_id"),
                        "candidate_revision_id": evidence.get("candidate_revision_id"),
                    }
                )
            elif config == "H1":
                result = run_config_h1_case(
                    ctx,
                    graph_paths=list(GRAPH_PATHS),
                    graphify_bin=graphify_bin,
                    graphify_query=_graphify_query(ticket),
                    **kwargs,
                )
                record.update(
                    {
                        "ok": True,
                        "citations_valid": result.citations_valid,
                        "graphify_hit_count": result.graphify_hit_count,
                        "finding_count": result.contract_evidence.get("finding_count"),
                        "change_ids": result.contract_evidence.get("change_ids"),
                        "baseline_revision_id": result.contract_evidence.get("baseline_revision_id"),
                        "candidate_revision_id": result.contract_evidence.get("candidate_revision_id"),
                        "impact_count": len(result.prediction.get("impacts") or []),
                        "rag_fallback_used": getattr(result, "rag_fallback_used", False),
                        "retrieval_probe": getattr(result, "retrieval_probe", None),
                    }
                )
            else:
                result = run_config_h2_case(
                    ctx,
                    graph_paths=list(GRAPH_PATHS),
                    graphify_bin=graphify_bin,
                    graphify_query=_graphify_query(ticket),
                    planning_snapshot=snapshot,
                    contract_id="pets",
                    baseline_bytes=BASELINE,
                    candidate_bytes=CANDIDATE,
                    d_pins=d_pins,
                    ask=ask,
                    ask_request_factory=AskRequest,
                    citation_context=citation_ctx,
                    shopnova_content=True,
                    evaluation_mode="exploratory",
                )
                record.update(
                    {
                        "ok": True,
                        "citations_valid": result.citations_valid,
                        "graphify_hit_count": result.graphify_hit_count,
                        "finding_count": result.contract_evidence.get("finding_count"),
                        "change_ids": result.contract_evidence.get("change_ids"),
                        "baseline_revision_id": result.contract_evidence.get("baseline_revision_id"),
                        "candidate_revision_id": result.contract_evidence.get("candidate_revision_id"),
                        "impact_count": len(result.prediction.get("impacts") or []),
                        "rag_fallback_used": getattr(result, "rag_fallback_used", False),
                        "retrieval_probe": getattr(result, "retrieval_probe", None),
                    }
                )
        except (ConfigERunnerError, ConfigHRunnerError, ConfigDRunnerError) as exc:
            record.update({"ok": False, "fail_closed": True, "error": str(exc)})
        except Exception as exc:
            record.update({"ok": False, "fail_closed": True, "error": f"{type(exc).__name__}: {exc}"})
        record["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        cases.append(record)
        print(json.dumps({"phase": "hybrid_case", "config": config, **{k: record.get(k) for k in ("case_id", "ok", "elapsed_ms", "citations_valid", "error")}}), flush=True)

    payload = {
        "config": config,
        "measured": True,
        "acceptance_grade": False,
        "label": "runtime_hybrid_not_dataset_benchmark",
        "workspace_reused": True,
        "indexed_documents": 589,
        "cases": cases,
        "successful_cases": sum(1 for c in cases if c.get("ok")),
        "precision": None,
        "recall": None,
        "f1": None,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    path = OUTPUT_DIR / f"config_{config.lower()}_runtime.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"phase": "hybrid_done", "config": config, "output": str(path)}), flush=True)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", nargs="+", default=["D", "E", "H1", "H2"])
    parser.add_argument("--case-ids", nargs="+", default=["SHN-1030", "SHN-187"])
    args = parser.parse_args()
    dataset = load_shopnova_v1()
    if "D" in {c.upper() for c in args.configs}:
        run_d(dataset.corpus_sha256)
    for config in args.configs:
        name = config.upper()
        if name in {"E", "H1", "H2"}:
            run_hybrid(name, list(args.case_ids))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
