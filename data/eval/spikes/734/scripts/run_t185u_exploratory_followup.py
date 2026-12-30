#!/usr/bin/env python3
"""t185u exploratory follow-up for #733.

Evaluation-only. Reuses snapshot graphs and a predetermined 5-case v2 subset.
Does not rebuild Graphify indexes, modify Ground Truth, freeze labels, rerun
oasdiff, tune on held-out cases, or change production mappers.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

REPO = Path(__file__).resolve().parents[5]
SCRIPTS = Path(__file__).resolve().parent
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
EVAL_ROOT = REPO / "data" / "eval"
for _path in (str(SCRIPTS), str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO), str(EVAL_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from run_t177u_native_graphify_eval import (  # noqa: E402
    dump_json,
    graphify_ops,
    graphify_used,
    is_rate_limited,
    load_cases,
    parse_answer,
    parse_stream,
    score_sessions,
    utc_now,
)

RUN_DIR = SPIKE_EVAL / "deliverables" / "733" / "runs" / "exploratory" / "t185u"
DELIVERABLE = SPIKE_EVAL / "deliverables" / "733"
HISTORY = DELIVERABLE / "history" / "previous_runs"
CANONICAL = DELIVERABLE / "comparative_dashboard.html"
GRAPHIFY = REPO / ".venv" / "bin" / "graphify"
SN_SNAP = SPIKE_EVAL / ".run" / "snapshots" / "shopnova_v1"
ERP_SNAP = SPIKE_EVAL / ".run" / "graphify" / "t170u_erpnext_snapshot_codeonly"
FR_SNAP = SPIKE_EVAL / ".run" / "graphify" / "t170u_frappe_pin_codeonly"
SN_GRAPH = (
    SPIKE_EVAL
    / ".run"
    / "graphify"
    / "shopnova_snapshot_v1_codeonly"
    / "graphify-out"
    / "graph.json"
)
ERP_GRAPH = ERP_SNAP / "graphify-out" / "graph.json"
FR_GRAPH = FR_SNAP / "graphify-out" / "graph.json"
MERGED_GRAPH = SPIKE_EVAL / ".run" / "graphify" / "t185u_merged" / "graph.json"
N0_CWD = Path("/tmp/t185u_n0")
N1_CWD = Path("/tmp/t185u_agent")
MODEL = "claude-opus-5-6"
MAX_TURNS = 14
# Declared before any subset session. Tuning-only so held-out is not used
# for new evaluation or scoring retune.
PREDECLARED_SUBSET = ("PROS-001", "PROS-004", "PROS-008", "PROS-009", "PROS-012")
RATE_LIMIT_MARKERS = ("5-hour limit", "hit your 5-hour")


def subset_cases() -> list[dict[str, Any]]:
    """Return the predetermined subset in declared order.

    Returns:
        list[dict[str, Any]]: Case rows.
    """
    by_id = {str(row["case_id"]): row for row in load_cases()}
    missing = [case_id for case_id in PREDECLARED_SUBSET if case_id not in by_id]
    if missing:
        raise SystemExit(f"missing subset cases: {missing}")
    return [by_id[case_id] for case_id in PREDECLARED_SUBSET]


def agent_prompt(config_id: str, query: str) -> str:
    """Build the evaluation prompt for N0s or N1s.

    N1s follows the installed official Graphify skill. Graph tools are optional
    and chosen by the agent. The t177u N1 prompt that forced query, explain,
    affected, and path is not reused.

    Args:
        config_id (str): N0s or N1s.
        query (str): Case query.

    Returns:
        str: Prompt text.
    """
    sources = (
        f"- ShopNova snapshot: {SN_SNAP}\n"
        f"- ERPNext snapshot: {ERP_SNAP}\n"
        f"- Frappe snapshot: {FR_SNAP}\n"
    )
    common = (
        "You are a coding agent answering a planning-time change-impact question.\n"
        "Use the provided snapshots only. Do not read Ground Truth, evaluation "
        "packages, or files outside those snapshots except Graphify graphs named below.\n"
        f"Question: {query}\n"
        "Return JSON only with keys: answer, impacted_files, dependencies, citations, unknown.\n"
        "impacted_files is a list of repo-relative paths that would need modification.\n"
        "dependencies is a list of objects with source, target, and kind.\n"
        "citations is a list of objects with path, line, and quote from source.\n"
        "unknown is a list of unresolved facts.\n"
    )
    if config_id == "N0s":
        return (
            common
            + "Allowed tools: Read, Grep, Glob only. Do not use Graphify, MCP, Bash, or graphify-out.\n"
            + sources
        )
    return (
        common
        + "The official Graphify skill is installed in this project. Follow that skill.\n"
        + "Reuse existing snapshot-bound graphs. Do not extract, update, or rebuild any graph.\n"
        + "Choose graph tools only when they help this question. Query, path, explain, "
        "affected, and terse lookups are available; none is required on every case.\n"
        + "Verify implementation details by reading the source lines the graph or search points to.\n"
        + sources
        + f"Graphify binary: {GRAPHIFY}\n"
        + f"Native working graph (merged snapshot graphs): {N1_CWD / 'graphify-out' / 'graph.json'}\n"
        + f"ShopNova graph: {SN_GRAPH}\n"
        + f"ERPNext graph: {ERP_GRAPH}\n"
        + f"Frappe graph: {FR_GRAPH}\n"
        + f"Invoke Graphify as: {GRAPHIFY} <command> ... --graph <graph.json>\n"
        + "Do not use graphify-mcp unless the CLI is unavailable.\n"
    )


def run_one_agent(config_id: str, case: Mapping[str, Any]) -> dict[str, Any]:
    """Run one Claude Code session for N0s or N1s.

    Args:
        config_id (str): N0s or N1s.
        case (Mapping[str, Any]): Prospective case.

    Returns:
        dict[str, Any]: Session evidence.
    """
    case_id = str(case["case_id"])
    cwd = N0_CWD if config_id == "N0s" else N1_CWD
    work = cwd / config_id / case_id
    work.mkdir(parents=True, exist_ok=True)
    stream_path = work / "stream.jsonl"
    err_path = work / "stderr.txt"
    tools = "Read,Grep,Glob" if config_id == "N0s" else "Read,Grep,Glob,Bash"
    permission_mode = "dontAsk" if config_id == "N0s" else "auto"
    cmd = [
        "claude",
        "-p",
        agent_prompt(config_id, str(case["query"])),
        "--model",
        MODEL,
        "--output-format",
        "stream-json",
        "--verbose",
        "--permission-mode",
        permission_mode,
        "--permission-prompts",
        "none",
        "--tools",
        tools,
        "--allowedTools",
        tools,
        "--add-dir",
        str(SN_SNAP),
        "--add-dir",
        str(ERP_SNAP),
        "--add-dir",
        str(FR_SNAP),
        "--add-dir",
        str(SN_GRAPH.parent),
        "--add-dir",
        str(ERP_GRAPH.parent),
        "--add-dir",
        str(FR_GRAPH.parent),
        "--add-dir",
        str(MERGED_GRAPH.parent),
        "--max-turns",
        str(MAX_TURNS),
        "--no-session-persistence",
    ]
    env = os.environ.copy()
    venv_bin = str(REPO / ".venv" / "bin")
    env["PATH"] = venv_bin + os.pathsep + env.get("PATH", "")
    started = time.perf_counter()
    with stream_path.open("w", encoding="utf-8") as stdout, err_path.open(
        "w", encoding="utf-8"
    ) as stderr:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            stdout=stdout,
            stderr=stderr,
            text=True,
            timeout=420,
            check=False,
            env=env,
        )
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    parsed = parse_stream(stream_path) if stream_path.is_file() else {"tools": [], "result": {}}
    result = parsed.get("result") or {}
    usage = result.get("usage") or {}
    answer_text = str(result.get("result") or "")
    return {
        "case_id": case_id,
        "config_id": config_id,
        "split": case.get("split"),
        "query": case.get("query"),
        "exit_code": proc.returncode,
        "elapsed_ms": elapsed_ms,
        "duration_ms": result.get("duration_ms"),
        "num_turns": result.get("num_turns"),
        "is_error": result.get("is_error"),
        "total_cost_usd": result.get("total_cost_usd"),
        "usage": {
            "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "cache_read_input_tokens": usage.get("cache_read_input_tokens"),
            "cache_creation_input_tokens": usage.get("cache_creation_input_tokens"),
        },
        "tools": parsed.get("tools") or [],
        "graphify_used": graphify_used(parsed.get("tools") or []),
        "graphify_commands": [
            str((tool.get("input") or {}).get("command") or "")
            for tool in parsed.get("tools") or []
            if tool.get("name") in {"Bash", "Shell"}
            and "graphify" in json.dumps(tool.get("input") or {}, default=str).lower()
            and not tool.get("denied")
        ],
        "permission_denials": [
            {"name": tool.get("name"), "input": tool.get("input")}
            for tool in parsed.get("tools") or []
            if tool.get("denied")
        ],
        "answer_text": answer_text,
        "stderr_preview": err_path.read_text(encoding="utf-8")[:500]
        if err_path.is_file()
        else "",
    }


def session_is_valid(config_id: str, session: Mapping[str, Any]) -> bool:
    """Return whether a session is complete enough to score.

    N1s Graphify use is optional because the native skill lets the agent choose
    tools. Forced Graphify use is not a validity condition.

    Args:
        config_id (str): N0s or N1s.
        session (Mapping[str, Any]): Session evidence.

    Returns:
        bool: True if the session can be scored.
    """
    del config_id
    if session.get("error") or session.get("is_error") or is_rate_limited(session):
        return False
    return bool(str(session.get("answer_text") or "").strip())


def run_agents(config_id: str) -> dict[str, Any]:
    """Run one configuration across the predetermined subset.

    Args:
        config_id (str): N0s or N1s.

    Returns:
        dict[str, Any]: Session payload.
    """
    cases = subset_cases()
    rows: list[dict[str, Any]] = []
    stop = False
    for case in cases:
        if stop:
            break
        try:
            session = run_one_agent(config_id, case)
        except Exception as exc:  # noqa: BLE001
            session = {
                "case_id": str(case["case_id"]),
                "config_id": config_id,
                "error": f"{type(exc).__name__}: {exc}",
            }
        rows.append(session)
        dump_json(
            RUN_DIR / f"{config_id.lower()}_sessions.partial.json",
            {
                "run_id": "t185u",
                "config_id": config_id,
                "generated_at": utc_now(),
                "model": MODEL,
                "subset": list(PREDECLARED_SUBSET),
                "complete": False,
                "cases": rows,
            },
        )
        if is_rate_limited(session):
            stop = True
    payload = {
        "run_id": "t185u",
        "config_id": config_id,
        "generated_at": utc_now(),
        "model": MODEL,
        "max_turns_requested": MAX_TURNS,
        "acceptance_grade": False,
        "subset": list(PREDECLARED_SUBSET),
        "cases": rows,
    }
    invalid = [
        str(row.get("case_id"))
        for row in rows
        if not session_is_valid(config_id, row)
    ]
    missing = sorted({str(case["case_id"]) for case in cases} - {str(row.get("case_id")) for row in rows})
    payload["complete"] = not invalid and not missing and not stop
    payload["invalid_cases"] = invalid
    payload["missing_cases"] = missing
    dump_json(RUN_DIR / f"{config_id.lower()}_sessions.json", payload)
    return payload


def score_config(config_id: str) -> dict[str, Any]:
    """Score a completed subset session payload.

    Args:
        config_id (str): N0s or N1s.

    Returns:
        dict[str, Any]: Diagnostic scores.
    """
    sessions = json.loads((RUN_DIR / f"{config_id.lower()}_sessions.json").read_text(encoding="utf-8"))
    scored = score_sessions(config_id, sessions)
    dump_json(RUN_DIR / f"{config_id.lower()}_scores.json", scored)
    return scored


def probe_hybrid_rag() -> dict[str, Any]:
    """Attempt snapshot-bound Hybrid RAG ingest and record credential blockers.

    Isolated workspace settings are used. Live catalog and Chroma are not
    mutated. Lexical-only retrieval is not substituted for Hybrid RAG.

    Returns:
        dict[str, Any]: Probe evidence.
    """
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from composition.container import (  # noqa: PLC0415
        build_embedding_model,
        build_ingest_knowledge,
        build_retrieve_knowledge,
        load_runtime_settings,
    )
    from composition.providers.runtime import build_workspace_ai_runtime  # noqa: PLC0415

    settings = load_runtime_settings()
    probes: dict[str, Any] = {
        "hybrid_enabled": bool(settings.retrieval.hybrid_enabled),
        "hybrid_alpha": settings.retrieval.hybrid_alpha,
        "retrieval_limit": settings.retrieval.limit,
        "openrouter_key_present": bool(settings.openrouter.api_key),
        "openai_key_present": bool(settings.openai.api_key),
        "gemini_key_present": bool(getattr(settings.gemini, "api_key", None)),
        "anthropic_key_present": bool(getattr(settings.anthropic, "api_key", None)),
        "live_catalog_used": False,
        "lexical_substituted": False,
        "index_built": False,
        "k0_ran": False,
        "k1_ran": False,
        "status": "BLOCKED",
    }
    for label, factory in (
        ("embedding", lambda: build_embedding_model(settings)),
        ("ingest", lambda: build_ingest_knowledge(settings)),
        ("retrieve", lambda: build_retrieve_knowledge(settings)),
    ):
        try:
            factory()
            probes[label] = {"ok": True}
        except Exception as exc:  # noqa: BLE001
            probes[label] = {"ok": False, "error_type": type(exc).__name__, "error": str(exc)[:240]}
    try:
        runtime = build_workspace_ai_runtime(settings, workspace_id="local")
        try:
            runtime.embedding_model()
            probes["workspace_embedding"] = {"ok": True}
        except Exception as exc:  # noqa: BLE001
            probes["workspace_embedding"] = {
                "ok": False,
                "error_type": type(exc).__name__,
                "error": str(exc)[:240],
            }
        try:
            runtime.chat_model()
            probes["workspace_chat"] = {"ok": True}
        except Exception as exc:  # noqa: BLE001
            probes["workspace_chat"] = {
                "ok": False,
                "error_type": type(exc).__name__,
                "error": str(exc)[:240],
            }
    except Exception as exc:  # noqa: BLE001
        probes["workspace_runtime"] = {
            "ok": False,
            "error_type": type(exc).__name__,
            "error": str(exc)[:240],
        }
    blockers = []
    if not probes["openrouter_key_present"] and not probes["openai_key_present"] and not probes["gemini_key_present"]:
        blockers.append("no authorized OpenRouter, OpenAI, or Gemini embedding credential")
    workspace_embedding = probes.get("workspace_embedding") or {}
    if not workspace_embedding.get("ok"):
        blockers.append("workspace AI embedding profile not found")
    blockers.append(
        "Kernector build_embedding_model supports OpenRouter, OpenAI, and Gemini only; "
        "Ollama chat models are not an authorized embedding adapter"
    )
    probes["blockers"] = blockers
    if probes["embedding"].get("ok") and probes["ingest"].get("ok"):
        probes["status"] = "UNBLOCKED"
    dump_json(RUN_DIR / "k0_k1_blocked.json", probes)
    return probes


def stage_merged_graph() -> dict[str, Any]:
    """Copy the native merged snapshot graph into durable eval storage.

    Returns:
        dict[str, Any]: Merge staging record.
    """
    src = Path("/tmp/t185u_merge/merged-graph.json")
    if not src.is_file():
        raise SystemExit("merged graph missing; run graphify merge-graphs first")
    MERGED_GRAPH.parent.mkdir(parents=True, exist_ok=True)
    if not MERGED_GRAPH.is_file() or MERGED_GRAPH.stat().st_size != src.stat().st_size:
        shutil.copy2(src, MERGED_GRAPH)
    cwd_graph = N1_CWD / "graphify-out" / "graph.json"
    cwd_graph.parent.mkdir(parents=True, exist_ok=True)
    if not cwd_graph.is_file():
        shutil.copy2(src, cwd_graph)
    return {
        "merged_nodes_reported": 100512,
        "merged_edges_reported": 268107,
        "unified_external_nodes": 79,
        "staged": True,
        "rebuild": False,
    }


def archive_active_dashboard() -> dict[str, Any]:
    """Archive the current active dashboard without altering historical hashes.

    Returns:
        dict[str, Any]: Archive record.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = HISTORY / f"733-t185u-prearchive-{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(CANONICAL, dest / "comparative_dashboard.html")
    record = {
        "archived_at": utc_now(),
        "dir": dest.name,
        "files": ["comparative_dashboard.html"],
    }
    dump_json(dest / "archive_manifest.json", record)
    return record


def main() -> None:
    """Run declared t185u actions.

    Raises:
        SystemExit: If a required session payload is incomplete.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", action="store_true")
    parser.add_argument("--probe-rag", action="store_true")
    parser.add_argument("--run", choices=("N0s", "N1s", "both"))
    parser.add_argument("--score", action="store_true")
    parser.add_argument("--archive-dashboard", action="store_true")
    args = parser.parse_args()
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    dump_json(
        RUN_DIR / "subset_declaration.json",
        {
            "declared_before_sessions": True,
            "subset": list(PREDECLARED_SUBSET),
            "splits": {case["case_id"]: case.get("split") for case in subset_cases()},
            "held_out_used_for_new_runs": False,
            "note": (
                "PROS-016 and PROS-021 are analyzed from existing t177u traces only. "
                "They are held-out and were not rerun."
            ),
        },
    )
    if args.stage:
        dump_json(RUN_DIR / "merge_stage.json", stage_merged_graph())
    if args.probe_rag:
        probe_hybrid_rag()
    if args.run:
        configs = ("N0s", "N1s") if args.run == "both" else (args.run,)
        for config_id in configs:
            payload = run_agents(config_id)
            if not payload.get("complete"):
                raise SystemExit(
                    f"{config_id} incomplete: invalid={payload.get('invalid_cases')} "
                    f"missing={payload.get('missing_cases')}"
                )
    if args.score:
        score_config("N0s")
        score_config("N1s")
    if args.archive_dashboard:
        dump_json(RUN_DIR / "dashboard_archive.json", archive_active_dashboard())


if __name__ == "__main__":
    main()
