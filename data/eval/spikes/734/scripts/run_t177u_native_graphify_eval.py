#!/usr/bin/env python3
"""t177u diagnostic native Graphify evaluation for #733.

Evaluation-only. Reuses existing snapshot graphs and prospective v2 cases.
Does not rebuild Graphify indexes, modify Ground Truth, freeze labels, rerun
oasdiff, or change production mappers. Official ERPNext six-question harness
is unpublished; this run is a methodology-inspired replication.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

REPO = Path(__file__).resolve().parents[5]
SPIKE_EVAL = Path(__file__).resolve().parents[1]
SPIKE_DOCS = REPO / "docs" / "spikes" / "734-planning-time-change-impact"
EVAL_ROOT = REPO / "data" / "eval"
for _path in (str(SPIKE_EVAL), str(SPIKE_DOCS), str(REPO), str(EVAL_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from shared.scoring.code_dependency_methodology import score_set_overlap  # noqa: E402
from shared.validation.packages import load_json  # noqa: E402

from run_t170u_exploratory_comparison import (  # noqa: E402
    normalize_source_path,
    prospective_dependency_gold,
    prospective_impact_gold,
    prospective_possible_files,
)

RUN_DIR = SPIKE_EVAL / "deliverables" / "733" / "runs" / "exploratory" / "t177u"
DELIVERABLE = SPIKE_EVAL / "deliverables" / "733"
HISTORY = DELIVERABLE / "history" / "previous_runs"
CANONICAL = DELIVERABLE / "comparative_dashboard.html"
T175U_HTML = DELIVERABLE / "runs" / "exploratory" / "t175u" / "comparative_dashboard.html"
T170U_CONTRACT = (
    DELIVERABLE / "runs" / "exploratory" / "t170u" / "contract_classification.json"
)
CASES_PATH = EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "cases.json"
GT_PATH = EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "ground_truth.json"
GRAPHIFY = REPO / ".venv" / "bin" / "graphify"
GRAPHIFY_MCP = REPO / ".venv" / "bin" / "graphify-mcp"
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
AGENT_CWD = Path("/tmp/t177u_agent")
MODEL = "claude-opus-5-6"
MAX_TURNS = 14
PATH_RE = re.compile(
    r"(?:shopnova|erpnext|frappe|playwright)/[A-Za-z0-9_./-]+\."
    r"(?:py|js|json|css|md|toml|yml|yaml|html)"
)
USERS_RE = re.compile(r"/Users/[^/\s\"']+")


def utc_now() -> str:
    """Return an ISO-8601 UTC timestamp.

    Returns:
        str: Current UTC time.
    """
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path) -> str:
    """Hash a file.

    Args:
        path (Path): File to hash.

    Returns:
        str: Hex digest.
    """
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def redact(value: Any) -> Any:
    """Strip workstation paths from evaluation artifacts.

    Args:
        value (Any): Nested JSON-compatible value.

    Returns:
        Any: Redacted copy.
    """
    if isinstance(value, str):
        text = value.replace(str(REPO), ".")
        text = USERS_RE.sub("<home>", text)
        return text
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        return {str(key): redact(item) for key, item in value.items()}
    return value


def dump_json(path: Path, payload: Mapping[str, Any]) -> None:
    """Write redacted JSON.

    Args:
        path (Path): Destination.
        payload (Mapping[str, Any]): Payload.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(redact(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def load_cases() -> list[dict[str, Any]]:
    """Load prospective v2 cases.

    Returns:
        list[dict[str, Any]]: Case rows.
    """
    payload = load_json(CASES_PATH)
    return list(payload.get("cases") or [])


def load_gt() -> dict[str, dict[str, Any]]:
    """Load prospective v2 Ground Truth keyed by case_id.

    Returns:
        dict[str, dict[str, Any]]: Ground Truth rows.
    """
    payload = load_json(GT_PATH)
    return {
        str(row["case_id"]): row
        for row in payload.get("cases") or []
        if isinstance(row, Mapping) and row.get("case_id")
    }


def graph_payload(path: Path) -> dict[str, Any]:
    """Load a Graphify graph JSON.

    Args:
        path (Path): graph.json path.

    Returns:
        dict[str, Any]: Graph payload.
    """
    return json.loads(path.read_text(encoding="utf-8"))


def graph_edges(payload: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return graph edges regardless of schema key.

    Args:
        payload (Mapping[str, Any]): Graph payload.

    Returns:
        list[Mapping[str, Any]]: Edge rows.
    """
    rows = payload.get("links") or payload.get("edges") or []
    return [row for row in rows if isinstance(row, Mapping)]


def source_file_of(node: Mapping[str, Any]) -> str:
    """Return a node's source file.

    Args:
        node (Mapping[str, Any]): Graph node.

    Returns:
        str: Source file or empty string.
    """
    return str(node.get("source_file") or "")


def summarize_graph(path: Path, snapshot: Path) -> dict[str, Any]:
    """Summarize native extraction coverage for one snapshot graph.

    Args:
        path (Path): graph.json.
        snapshot (Path): Snapshot root.

    Returns:
        dict[str, Any]: Coverage summary.
    """
    payload = graph_payload(path)
    nodes = [row for row in payload.get("nodes") or [] if isinstance(row, Mapping)]
    edges = graph_edges(payload)
    by_id = {str(node.get("id")): node for node in nodes}
    json_files = sorted(
        {source_file_of(node) for node in nodes if source_file_of(node).endswith(".json")}
    )
    doctype_json_nodes = [
        name for name in json_files if "/doctype/" in name.replace("\\", "/")
    ]
    cross_file = 0
    js_to_python = 0
    hooks_degree = 0
    for edge in edges:
        src = by_id.get(str(edge.get("source") or edge.get("from") or ""))
        dst = by_id.get(str(edge.get("target") or edge.get("to") or ""))
        if not src or not dst:
            continue
        src_file = source_file_of(src)
        dst_file = source_file_of(dst)
        if src_file and dst_file and src_file != dst_file:
            cross_file += 1
            if src_file.endswith(".js") and dst_file.endswith(".py"):
                js_to_python += 1
            if dst_file.endswith(".js") and src_file.endswith(".py"):
                js_to_python += 1
        if src_file.endswith("hooks.py") or dst_file.endswith("hooks.py"):
            hooks_degree += 1
    snapshot_json = list(snapshot.rglob("*.json")) if snapshot.is_dir() else []
    snapshot_doctype = [
        item
        for item in snapshot_json
        if "/doctype/" in str(item).replace("\\", "/")
    ]
    return {
        "graph": str(path.relative_to(REPO)),
        "nodes": len(nodes),
        "edges": len(edges),
        "json_source_files_in_graph": len(json_files),
        "json_source_files_sample": json_files[:12],
        "doctype_json_files_in_graph": len(doctype_json_nodes),
        "snapshot_json_files": len(snapshot_json),
        "snapshot_doctype_json_files": len(snapshot_doctype),
        "cross_file_edges": cross_file,
        "js_python_edges": js_to_python,
        "hooks_incident_edges": hooks_degree,
        "nodes_missing_source_file": sum(1 for node in nodes if not source_file_of(node)),
    }


def run_graphify(args: list[str], *, timeout: int = 90) -> dict[str, Any]:
    """Run the official Graphify CLI against an existing graph.

    Args:
        args (list[str]): CLI arguments after the binary.
        timeout (int): Seconds before abort.

    Returns:
        dict[str, Any]: Command trace.
    """
    started = time.perf_counter()
    proc = subprocess.run(
        [str(GRAPHIFY), *args],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    stdout = proc.stdout or ""
    return {
        "args": args,
        "exit_code": proc.returncode,
        "elapsed_ms": elapsed_ms,
        "stdout_preview": stdout[:2500],
        "stderr_preview": (proc.stderr or "")[:500],
        "mentioned_files": sorted(set(PATH_RE.findall(stdout))),
    }


def extract_json_decline_probe() -> dict[str, Any]:
    """Confirm native Graphify declines Frappe DocType JSON.

    Returns:
        dict[str, Any]: Probe result.
    """
    from graphify.extract import extract_json

    sample = SN_SNAP / "shopnova" / "shopnova" / "doctype" / "sn_ops_dashboard" / "sn_ops_dashboard.json"
    if not sample.is_file():
        sample = next(SN_SNAP.rglob("sn_ops_dashboard.json"))
    result = extract_json(sample)
    return {
        "sample": str(sample.relative_to(REPO)),
        "nodes": len(result.get("nodes") or []),
        "edges": len(result.get("edges") or []),
        "skipped": result.get("skipped"),
        "error": result.get("error"),
    }


def hybrid_rag_blockers() -> dict[str, Any]:
    """Record why actual Hybrid RAG cannot run on these snapshot cases.

    Returns:
        dict[str, Any]: Blocker evidence.
    """
    evidence: dict[str, Any] = {
        "status": "BLOCKED",
        "never_substituted_lexical": True,
        "reasons": [],
    }
    try:
        from infrastructure.config import load_settings

        settings = load_settings()
        retrieval = getattr(settings, "retrieval", None)
        evidence["hybrid_enabled"] = bool(getattr(retrieval, "hybrid_enabled", False))
        evidence["hybrid_alpha"] = getattr(retrieval, "hybrid_alpha", None)
        evidence["retrieval_limit"] = getattr(retrieval, "limit", None)
    except Exception as exc:  # noqa: BLE001
        evidence["settings_error"] = type(exc).__name__
        evidence["reasons"].append("settings_unavailable")
    catalog = REPO / "data" / "catalog" / "catalog.sqlite"
    if catalog.is_file():
        import sqlite3

        conn = sqlite3.connect(catalog)
        count = conn.execute("select count(*) from catalog_documents").fetchone()[0]
        sources = conn.execute(
            "select source_type, count(*) from catalog_documents group by 1"
        ).fetchall()
        creds = conn.execute(
            "select count(*) from workspace_ai_credentials"
        ).fetchone()[0]
        conn.close()
        evidence["catalog_documents"] = count
        evidence["catalog_source_types"] = {str(k): int(v) for k, v in sources}
        evidence["workspace_ai_credentials"] = creds
    chroma = REPO / "data" / "chroma"
    evidence["chroma_persist_exists"] = chroma.exists()
    evidence["snapshot_bound_hybrid_index"] = False
    evidence["embedding_api_key_present"] = bool(
        os.environ.get("OPENROUTER_API_KEY") or os.environ.get("OPENAI_API_KEY")
    )
    evidence["reasons"].extend(
        [
            "live catalog is GitHub/Jira/knowledge docs, not ShopNova/ERPNext/Frappe snapshots",
            "no reconstructable planning-time ticket snapshots for Config A/K0",
            "no snapshot-bound hybrid index",
            "embedding credentials absent",
        ]
    )
    return evidence


def collect_audit() -> dict[str, Any]:
    """Collect installed Graphify capability and extraction-gap evidence.

    Returns:
        dict[str, Any]: Audit payload.
    """
    version = subprocess.run(
        [str(GRAPHIFY), "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    help_text = subprocess.run(
        [str(GRAPHIFY), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    mcp_help = subprocess.run(
        [str(GRAPHIFY_MCP), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    skill_installed = any(
        path.is_file()
        for path in (
            Path.home() / ".cursor" / "skills" / "graphify" / "SKILL.md",
            REPO / ".cursor" / "skills" / "graphify" / "SKILL.md",
            REPO / ".agents" / "skills" / "graphify" / "SKILL.md",
        )
    )
    native_probes = {
        "query_pros001": run_graphify(
            [
                "query",
                "Add a Cancelled SRE count card to the Stock Reservation Entry list, using native Cancelled status.",
                "--graph",
                str(SN_GRAPH),
            ]
        ),
        "def_reservation_counters": run_graphify(
            ["def", "reservation_counters", "--graph", str(SN_GRAPH)]
        ),
        "callers_reservation_counters": run_graphify(
            ["callers", "reservation_counters", "--graph", str(SN_GRAPH)]
        ),
        "explain_hooks": run_graphify(
            ["explain", "shopnova_hooks", "--graph", str(SN_GRAPH)]
        ),
        "path_js_to_python": run_graphify(
            [
                "path",
                "inject_counter_bar",
                "reservation_counters",
                "--graph",
                str(SN_GRAPH),
            ]
        ),
        "affected_sre_list": run_graphify(
            ["affected", "sre_list.js", "--graph", str(SN_GRAPH)]
        ),
        "query_doctype_json": run_graphify(
            ["query", "sn_ops_dashboard.json", "--graph", str(SN_GRAPH)]
        ),
    }
    payload = {
        "run_id": "t177u",
        "generated_at": utc_now(),
        "acceptance_grade": False,
        "approval_status": "draft",
        "official_package": "graphifyy",
        "installed_version_stdout": (version.stdout or version.stderr or "").strip(),
        "cli_present": GRAPHIFY.is_file(),
        "mcp_binary_present": GRAPHIFY_MCP.is_file(),
        "mcp_help_ok": mcp_help.returncode == 0,
        "cli_commands_documented": [
            name
            for name in (
                "query",
                "path",
                "explain",
                "affected",
                "def",
                "callers",
                "callees",
                "extract",
                "install",
                "merge-graphs",
            )
            if name in (help_text.stdout or "")
        ],
        "skill_packaged": True,
        "skill_installed_in_cursor_or_agents": skill_installed,
        "graphs_reused": True,
        "rebuild_required": False,
        "rebuild_reason": (
            "DocType JSON is declined by native extract_json as data JSON; "
            "rebuild would not add those nodes."
        ),
        "extract_json_doctype_probe": extract_json_decline_probe(),
        "shopnova": summarize_graph(SN_GRAPH, SN_SNAP),
        "erpnext": summarize_graph(ERP_GRAPH, ERP_SNAP),
        "frappe": summarize_graph(FR_GRAPH, FR_SNAP),
        "native_cli_probes": native_probes,
        "g1_g7_vs_native": {
            "native_skill": (
                "Existing graph first; terse def/callers/callees for structural "
                "lookups; query/path/explain/affected; iterative source Read."
            ),
            "g1": (
                "Kernector eval variant: sentence queries plus affected plus "
                "registration recovery. Registration recovery is Kernector "
                "enrichment, not native Graphify."
            ),
            "g7": (
                "Kernector eval variant: G5 plus entity-aware rerank and file "
                "budget. File retrieval only; not native graph traversal answers."
            ),
            "framework_enrichment": (
                "poc/graphify_framework_enrichment.py is Kernector evaluation-only."
            ),
        },
        "hybrid_rag": hybrid_rag_blockers(),
        "official_erpnext_benchmark": official_benchmark_status(),
    }
    dump_json(RUN_DIR / "audit.json", payload)
    return payload


def official_benchmark_status() -> dict[str, Any]:
    """Record official ERPNext benchmark reproducibility.

    Returns:
        dict[str, Any]: Reproduction status.
    """
    return {
        "label": "methodology-inspired replication",
        "official_reproduction": False,
        "source": "https://github.com/Graphify-Labs/graphify/blob/v8/BENCHMARKS.md",
        "documented": {
            "suite": "ERPNext cross-tool",
            "n_questions": 6,
            "agent": "Claude Opus 4.8",
            "max_turns": 14,
            "floor": "grep/read/list plus one code-intelligence tool",
            "judge": "Kimi K2.6",
            "metric": "key-fact coverage = (covered + 0.5*partial)/total",
            "claimed_graphify_coverage": 0.820,
            "claimed_grep_coverage": 0.708,
            "claimed_tokens_per_query": 140000,
        },
        "blockers": [
            "official six questions unpublished in Graphify-Labs/graphify v8 tree",
            "crosstool harness unpublished",
            "MOONSHOT_API_KEY unset; Kimi K2.6 judge unavailable",
            "available coding-agent model is claude-opus-5-6, not Opus 4.8",
            "no paid API or additional paid services installed",
        ],
        "claimed_scores_are_not_kernector_measurements": True,
        "replication_corpus": "prospective v2 ShopNova cases with ShopNova/ERPNext/Frappe snapshots",
        "replication_model": MODEL,
        "replication_max_turns_requested": MAX_TURNS,
    }


def collect_native_cli_traces() -> dict[str, Any]:
    """Run native Graphify query on reused graphs for each prospective case.

    Returns:
        dict[str, Any]: Per-case CLI traces.
    """
    rows = []
    for case in load_cases():
        query = str(case["query"])
        traces = {
            "shopnova": run_graphify(["query", query, "--graph", str(SN_GRAPH)]),
            "erpnext": run_graphify(["query", query, "--graph", str(ERP_GRAPH)]),
            "frappe": run_graphify(["query", query, "--graph", str(FR_GRAPH)]),
        }
        rows.append(
            {
                "case_id": case["case_id"],
                "split": case.get("split"),
                "query": query,
                "traces": traces,
            }
        )
    payload = {
        "run_id": "t177u",
        "generated_at": utc_now(),
        "note": (
            "Native CLI query traces are diagnostic capability evidence. "
            "They are not N1 agent results."
        ),
        "cases": rows,
    }
    dump_json(RUN_DIR / "native_cli_traces.json", payload)
    return payload


def agent_prompt(config_id: str, query: str) -> str:
    """Build the identical evaluation prompt for N0 or N1.

    Args:
        config_id (str): N0 or N1.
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
    if config_id == "N0":
        return (
            common
            + "Allowed tools: Read, Grep, Glob only. Do not use Graphify, MCP, Bash, or graphify-out.\n"
            + sources
        )
    return (
        common
        + "Allowed tools: Read, Grep, Glob, and Bash for official Graphify CLI only.\n"
        + "You MUST use native Graphify graph queries before answering. Use query, "
        "and where appropriate def/callers/callees, affected, path, and explain. "
        "Then verify claims by reading source files. Do not treat Graphify output as "
        "file retrieval alone.\n"
        + sources
        + f"Graphify binary: {GRAPHIFY}\n"
        + f"ShopNova graph: {SN_GRAPH}\n"
        + f"ERPNext graph: {ERP_GRAPH}\n"
        + f"Frappe graph: {FR_GRAPH}\n"
        + f"Invoke Graphify as: {GRAPHIFY} <command> ... --graph <graph.json>\n"
        + "Do not use graphify-mcp unless the CLI is unavailable.\n"
    )


def _tool_result_text(content: Any) -> str:
    """Flatten a Claude tool_result payload to text.

    Args:
        content (Any): Tool result content.

    Returns:
        str: Flattened text.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, Mapping):
                parts.append(str(item.get("text") or item.get("content") or ""))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    return str(content or "")


def parse_stream(path: Path) -> dict[str, Any]:
    """Parse Claude stream-json into traces and the final result.

    Args:
        path (Path): stream-json output.

    Returns:
        dict[str, Any]: Parsed session.
    """
    tools: list[dict[str, Any]] = []
    pending: dict[str, dict[str, Any]] = {}
    result: dict[str, Any] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "assistant":
            message = event.get("message") or {}
            for content in message.get("content") or []:
                if isinstance(content, Mapping) and content.get("type") == "tool_use":
                    row = {
                        "id": content.get("id"),
                        "name": content.get("name"),
                        "input": content.get("input"),
                        "denied": False,
                        "result_preview": "",
                    }
                    tools.append(row)
                    if row.get("id"):
                        pending[str(row["id"])] = row
        if event.get("type") == "user":
            message = event.get("message") or {}
            content = message.get("content")
            if isinstance(content, list):
                for item in content:
                    if not isinstance(item, Mapping) or item.get("type") != "tool_result":
                        continue
                    tool_id = str(item.get("tool_use_id") or "")
                    row = pending.get(tool_id)
                    text = _tool_result_text(item.get("content"))
                    # Graphify CLI non-zero exits (for example path-not-found)
                    # are tool errors, not permission denials.
                    denied = (
                        "permission to use" in text.lower()
                        and "denied" in text.lower()
                    )
                    if row is not None:
                        row["denied"] = denied
                        row["result_preview"] = text[:500]
        if event.get("type") == "result":
            result = event
    denials = result.get("permission_denials") or []
    denied_ids = {
        str(item.get("tool_use_id"))
        for item in denials
        if isinstance(item, Mapping) and item.get("tool_use_id")
    }
    for row in tools:
        if str(row.get("id") or "") in denied_ids:
            row["denied"] = True
    return {"tools": tools, "result": result}


def graphify_used(tools: Iterable[Mapping[str, Any]]) -> bool:
    """Return whether traces show successful native Graphify CLI use.

    Args:
        tools (Iterable[Mapping[str, Any]]): Tool calls.

    Returns:
        bool: True if a Graphify command executed without denial.
    """
    for tool in tools:
        if tool.get("denied"):
            continue
        blob = json.dumps(tool, default=str).lower()
        preview = str(tool.get("result_preview") or "").lower()
        if "permission to use" in preview and "denied" in preview:
            continue
        if "graphify" in blob and tool.get("name") in {"Bash", "Shell"}:
            if preview.strip() or tool.get("result_preview") == "":
                # Empty preview is allowed only when the call was not denied;
                # executed Graphify queries normally return node/edge text.
                if "denied" not in preview:
                    return True
        if str(tool.get("name") or "").lower().startswith("graphify"):
            return True
    return False


RATE_LIMIT_MARKERS = ("5-hour limit", "rate_limit", "hit your")


def is_rate_limited(session: Mapping[str, Any]) -> bool:
    """Return whether a session failed because of a Claude usage limit.

    Args:
        session (Mapping[str, Any]): Session evidence.

    Returns:
        bool: True if the session is rate-limited.
    """
    text = str(session.get("answer_text") or "").lower()
    if session.get("is_error") and any(marker in text for marker in RATE_LIMIT_MARKERS):
        return True
    return any(marker in text for marker in ("5-hour limit", "hit your 5-hour"))


def session_from_stream(
    config_id: str, case: Mapping[str, Any], *, elapsed_ms: float | None = None
) -> dict[str, Any] | None:
    """Rebuild a session record from an existing stream, if present.

    Args:
        config_id (str): N0 or N1.
        case (Mapping[str, Any]): Prospective case.
        elapsed_ms (float | None): Optional measured latency.

    Returns:
        dict[str, Any] | None: Session evidence, or None if no stream exists.
    """
    case_id = str(case["case_id"])
    work = AGENT_CWD / config_id / case_id
    stream_path = work / "stream.jsonl"
    err_path = work / "stderr.txt"
    if not stream_path.is_file() or stream_path.stat().st_size == 0:
        return None
    parsed = parse_stream(stream_path)
    result = parsed.get("result") or {}
    if not result:
        return None
    usage = result.get("usage") or {}
    answer_text = str(result.get("result") or "")
    return {
        "case_id": case_id,
        "config_id": config_id,
        "split": case.get("split"),
        "query": case.get("query"),
        "exit_code": 0 if not result.get("is_error") else 1,
        "elapsed_ms": elapsed_ms if elapsed_ms is not None else result.get("duration_ms"),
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
            {
                "name": tool.get("name"),
                "input": tool.get("input"),
            }
            for tool in parsed.get("tools") or []
            if tool.get("denied")
        ],
        "answer_text": answer_text,
        "stderr_preview": err_path.read_text(encoding="utf-8")[:500]
        if err_path.is_file()
        else "",
        "reused_stream": True,
    }


def session_is_valid(config_id: str, session: Mapping[str, Any]) -> bool:
    """Return whether a session is complete enough to score.

    Args:
        config_id (str): N0 or N1.
        session (Mapping[str, Any]): Session evidence.

    Returns:
        bool: True if the session can be scored.
    """
    if session.get("error") or session.get("is_error") or is_rate_limited(session):
        return False
    if not str(session.get("answer_text") or "").strip():
        return False
    if config_id == "N1" and not session.get("graphify_used"):
        return False
    return True


def run_one_agent(config_id: str, case: Mapping[str, Any]) -> dict[str, Any]:
    """Run one Claude Code session for N0 or N1.

    Args:
        config_id (str): N0 or N1.
        case (Mapping[str, Any]): Prospective case.

    Returns:
        dict[str, Any]: Session evidence.
    """
    case_id = str(case["case_id"])
    work = AGENT_CWD / config_id / case_id
    work.mkdir(parents=True, exist_ok=True)
    stream_path = work / "stream.jsonl"
    err_path = work / "stderr.txt"
    tools = "Read,Grep,Glob" if config_id == "N0" else "Read,Grep,Glob,Bash"
    permission_mode = "dontAsk" if config_id == "N0" else "auto"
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
            cwd=str(AGENT_CWD),
            stdout=stdout,
            stderr=stderr,
            text=True,
            timeout=360,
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
            {
                "name": tool.get("name"),
                "input": tool.get("input"),
            }
            for tool in parsed.get("tools") or []
            if tool.get("denied")
        ],
        "answer_text": answer_text,
        "stderr_preview": err_path.read_text(encoding="utf-8")[:500]
        if err_path.is_file()
        else "",
    }


def run_agents(config_id: str, *, workers: int = 2) -> dict[str, Any]:
    """Run N0 or N1 across all prospective cases.

    Reuses valid existing streams. Stops scheduling new sessions after a Claude
    usage-limit rejection so remaining cases are not filled with error traces.

    Args:
        config_id (str): N0 or N1.
        workers (int): Concurrent Claude sessions.

    Returns:
        dict[str, Any]: Config results.

    Raises:
        SystemExit: If any case is incomplete after the run.
    """
    cases = load_cases()
    rows: list[dict[str, Any]] = []
    pending: list[Mapping[str, Any]] = []
    for case in cases:
        reused = session_from_stream(config_id, case)
        if reused is not None and session_is_valid(config_id, reused):
            rows.append(reused)
        else:
            pending.append(case)
    stop = False
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        in_flight: dict[Any, str] = {}
        pending_iter = iter(pending)

        def _submit_next() -> None:
            if stop:
                return
            try:
                case = next(pending_iter)
            except StopIteration:
                return
            in_flight[pool.submit(run_one_agent, config_id, case)] = str(case["case_id"])

        for _ in range(max(1, workers)):
            _submit_next()
        while in_flight:
            done = next(as_completed(list(in_flight)))
            case_id = in_flight.pop(done)
            try:
                session = done.result()
            except Exception as exc:  # noqa: BLE001
                session = {
                    "case_id": case_id,
                    "config_id": config_id,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            rows.append(session)
            if is_rate_limited(session):
                stop = True
            elif not stop:
                _submit_next()
            dump_json(
                RUN_DIR / f"{config_id.lower()}_sessions.partial.json",
                {
                    "run_id": "t177u",
                    "config_id": config_id,
                    "generated_at": utc_now(),
                    "model": MODEL,
                    "max_turns_requested": MAX_TURNS,
                    "acceptance_grade": False,
                    "complete": False,
                    "cases": sorted(rows, key=lambda row: str(row.get("case_id"))),
                },
            )
    rows.sort(key=lambda row: str(row.get("case_id")))
    payload = {
        "run_id": "t177u",
        "config_id": config_id,
        "generated_at": utc_now(),
        "model": MODEL,
        "max_turns_requested": MAX_TURNS,
        "acceptance_grade": False,
        "cases": rows,
    }
    invalid = [
        str(row.get("case_id"))
        for row in rows
        if not session_is_valid(config_id, row)
    ]
    missing = sorted(
        {str(case["case_id"]) for case in cases}
        - {str(row.get("case_id")) for row in rows}
    )
    if invalid or missing or stop:
        payload["complete"] = False
        payload["invalid_cases"] = invalid
        payload["missing_cases"] = missing
        dump_json(RUN_DIR / f"{config_id.lower()}_sessions.partial.json", payload)
        raise SystemExit(
            f"{config_id} incomplete: invalid={invalid} missing={missing} "
            f"rate_limited={stop}"
        )
    payload["complete"] = True
    dump_json(RUN_DIR / f"{config_id.lower()}_sessions.json", payload)
    return payload


def parse_answer(text: str) -> dict[str, Any]:
    """Parse the agent's JSON answer, falling back to path extraction.

    Args:
        text (str): Agent result text.

    Returns:
        dict[str, Any]: Parsed answer.
    """
    blob = text.strip()
    if blob.startswith("```"):
        blob = re.sub(r"^```(?:json)?\s*", "", blob)
        blob = re.sub(r"\s*```$", "", blob)
    try:
        payload = json.loads(blob)
        if isinstance(payload, dict):
            return payload
    except json.JSONDecodeError:
        start = blob.find("{")
        end = blob.rfind("}")
        if start >= 0 and end > start:
            try:
                payload = json.loads(blob[start : end + 1])
                if isinstance(payload, dict):
                    return payload
            except json.JSONDecodeError:
                pass
    return {
        "answer": text,
        "impacted_files": PATH_RE.findall(text),
        "dependencies": [],
        "citations": [],
        "unknown": ["unparsed_agent_output"],
        "parse_fallback": True,
    }


def strip_symbol(path: str) -> str:
    """Drop a ``::symbol`` suffix from a predicted path.

    Args:
        path (str): Raw path or symbol identifier.

    Returns:
        str: File path without a symbol suffix.
    """
    text = str(path or "").strip()
    if "::" in text:
        text = text.split("::", 1)[0]
    return text


def normalize_files(values: Iterable[Any]) -> list[str]:
    """Normalize predicted file paths.

    Args:
        values (Iterable[Any]): Raw paths or row objects.

    Returns:
        list[str]: Unique package-relative paths.
    """
    files: list[str] = []
    for item in values or []:
        if isinstance(item, Mapping):
            raw = str(item.get("path") or item.get("file") or "")
        else:
            raw = str(item)
        path = normalize_source_path(strip_symbol(raw))
        if path and path not in files:
            files.append(path)
    return files


def predicted_dependencies(answer: Mapping[str, Any]) -> list[str]:
    """Normalize predicted dependency identifiers.

    Args:
        answer (Mapping[str, Any]): Parsed answer.

    Returns:
        list[str]: source->kind->target rows.
    """
    rows: list[str] = []
    for edge in answer.get("dependencies") or []:
        if not isinstance(edge, Mapping):
            continue
        source = normalize_source_path(strip_symbol(str(edge.get("source") or "")))
        target = normalize_source_path(strip_symbol(str(edge.get("target") or "")))
        kind = str(edge.get("kind") or "unspecified")
        if source and target:
            rows.append(f"{source}->{kind}->{target}")
    return rows


def predicted_file_pairs(answer: Mapping[str, Any]) -> list[str]:
    """Normalize predicted dependencies to ``source->target`` file pairs.

    Args:
        answer (Mapping[str, Any]): Parsed answer.

    Returns:
        list[str]: Unique file-pair identifiers.
    """
    rows: list[str] = []
    for edge in answer.get("dependencies") or []:
        if not isinstance(edge, Mapping):
            continue
        source = normalize_source_path(strip_symbol(str(edge.get("source") or "")))
        target = normalize_source_path(strip_symbol(str(edge.get("target") or "")))
        if source and target:
            ident = f"{source}->{target}"
            if ident not in rows:
                rows.append(ident)
    return rows


def gold_file_pairs(gold: Mapping[str, Any]) -> list[str]:
    """Return Ground Truth dependency file pairs.

    Args:
        gold (Mapping[str, Any]): Ground Truth case.

    Returns:
        list[str]: ``source->target`` identifiers.
    """
    rows: list[str] = []
    for edge in gold.get("expected_dependencies") or []:
        if not isinstance(edge, Mapping):
            continue
        source = str(edge.get("source") or edge.get("source_file") or "")
        target = str(edge.get("target") or edge.get("target_file") or "")
        if source and target:
            ident = f"{source}->{target}"
            if ident not in rows:
                rows.append(ident)
    return rows


def score_overlap_metrics(
    predicted: Iterable[str] | None,
    gold: Iterable[str] | None,
    *,
    possible: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Score set overlap and attach Precision, Recall, and F1.

    Empty gold stays unscored. Possible files are neither required nor
    penalized.

    Args:
        predicted (Iterable[str] | None): Predicted identifiers.
        gold (Iterable[str] | None): Gold identifiers.
        possible (Iterable[str] | None): Optional identifiers. Keyword-only.

    Returns:
        dict[str, Any]: Overlap counts and metrics.
    """
    gold_list = [str(item) for item in (gold or []) if str(item)]
    predicted_list = [str(item) for item in (predicted or []) if str(item)]
    if not gold_list:
        return {
            "scored": False,
            "reason": "empty_gold",
            "true_positive": 0,
            "false_positive": 0,
            "false_negative": 0,
            "precision": None,
            "recall": None,
            "f1": None,
        }
    overlap = dict(score_set_overlap(predicted_list, gold_list, possible=possible))
    if not overlap.get("scored"):
        overlap.update({"precision": None, "recall": None, "f1": None})
        return overlap
    tp = int(overlap["true_positive"])
    fp = int(overlap["false_positive"])
    fn = int(overlap["false_negative"])
    precision = (tp / (tp + fp)) if (tp + fp) else 0.0
    recall = (tp / (tp + fn)) if (tp + fn) else None
    f1 = None
    if recall is not None and (precision + recall):
        f1 = 2 * precision * recall / (precision + recall)
    elif recall is not None:
        f1 = 0.0
    overlap["precision"] = precision
    overlap["recall"] = recall
    overlap["f1"] = f1
    return overlap


def snapshot_path_exists(path: str) -> bool:
    """Return whether a cited path exists in a reused snapshot.

    Args:
        path (str): Package-relative path.

    Returns:
        bool: True if the file exists.
    """
    mapping = {
        "shopnova/": SN_SNAP,
        "erpnext/": ERP_SNAP,
        "frappe/": FR_SNAP,
    }
    for prefix, root in mapping.items():
        if path.startswith(prefix):
            return (root / path).is_file() or (root / path.split("/", 1)[-1]).is_file()
    return False


def score_sessions(config_id: str, sessions: Mapping[str, Any]) -> dict[str, Any]:
    """Score one agent configuration against prospective Ground Truth.

    Args:
        config_id (str): N0 or N1.
        sessions (Mapping[str, Any]): Session payload.

    Returns:
        dict[str, Any]: Diagnostic scores.
    """
    gt = load_gt()
    cases = {str(row["case_id"]): row for row in load_cases()}
    scored_rows = []
    for session in sessions.get("cases") or []:
        case_id = str(session.get("case_id"))
        gold = gt.get(case_id) or {}
        answer = parse_answer(str(session.get("answer_text") or ""))
        predicted_impact = normalize_files(answer.get("impacted_files") or [])
        required = prospective_impact_gold(gold)
        possible = prospective_possible_files(gold)
        impact = score_overlap_metrics(
            predicted_impact, required, possible=possible
        )
        dep_gold = prospective_dependency_gold(gold)
        dep_pred = predicted_dependencies(answer)
        deps = score_overlap_metrics(dep_pred, dep_gold)
        pair_gold = gold_file_pairs(gold)
        pair_pred = predicted_file_pairs(answer)
        pair_deps = score_overlap_metrics(pair_pred, pair_gold)
        facts = list(required)
        for edge in gold.get("expected_dependencies") or []:
            if isinstance(edge, Mapping):
                for key in ("source", "target"):
                    path = str(edge.get(key) or "")
                    if path and path not in facts:
                        facts.append(path)
        mentioned = set(predicted_impact)
        mentioned.update(PATH_RE.findall(json.dumps(answer)))
        covered = [fact for fact in facts if fact in mentioned]
        citations = answer.get("citations") or []
        cited_paths = []
        grounded = 0
        for citation in citations:
            path = ""
            if isinstance(citation, Mapping):
                path = normalize_source_path(str(citation.get("path") or ""))
            else:
                path = normalize_source_path(str(citation))
            path = normalize_source_path(strip_symbol(path)) if path else ""
            if path:
                cited_paths.append(path)
                if snapshot_path_exists(path):
                    grounded += 1
        false_positives = [
            path
            for path in predicted_impact
            if path not in required and path not in possible
        ]
        correctness = None
        if required:
            correctness = 1.0 if set(required).issubset(set(predicted_impact)) else 0.0
        elif not predicted_impact:
            correctness = 1.0
        else:
            extra = [path for path in predicted_impact if path not in possible]
            correctness = 1.0 if not extra else 0.0
        scored_rows.append(
            {
                "case_id": case_id,
                "split": (cases.get(case_id) or {}).get("split"),
                "config_id": config_id,
                "graphify_used": session.get("graphify_used"),
                "graphify_ops": graphify_ops(session.get("graphify_commands") or []),
                "graphify_commands": session.get("graphify_commands") or [],
                "tool_names": [
                    str(tool.get("name")) for tool in session.get("tools") or []
                ],
                "num_turns": session.get("num_turns"),
                "elapsed_ms": session.get("elapsed_ms"),
                "total_cost_usd": session.get("total_cost_usd"),
                "usage": session.get("usage"),
                "predicted_impact": predicted_impact,
                "required_impact": required,
                "impact": impact,
                "predicted_dependencies": dep_pred,
                "dependency_gold": dep_gold,
                "dependencies": deps,
                "predicted_file_pairs": pair_pred,
                "file_pair_gold": pair_gold,
                "file_pair_dependencies": pair_deps,
                "key_facts": facts,
                "key_facts_covered": covered,
                "key_fact_coverage": (len(covered) / len(facts)) if facts else None,
                "citation_count": len(cited_paths),
                "citation_grounded": grounded,
                "citation_grounding": (grounded / len(cited_paths))
                if cited_paths
                else None,
                "false_positives": false_positives,
                "answer_correctness": correctness,
                "parse_fallback": bool(answer.get("parse_fallback")),
                "error": session.get("error"),
            }
        )
    return {
        "config_id": config_id,
        "cases": scored_rows,
        "summary": summarize_scores(scored_rows),
    }


GRAPHIFY_OPS = ("query", "path", "explain", "affected", "def", "callers", "callees")


def graphify_ops(commands: Iterable[str]) -> list[str]:
    """Return native Graphify operations observed in CLI commands.

    Args:
        commands (Iterable[str]): Executed Graphify command strings.

    Returns:
        list[str]: Sorted unique operation names.
    """
    found: set[str] = set()
    blob = "\n".join(str(item) for item in commands).lower()
    for op in GRAPHIFY_OPS:
        if re.search(rf"\bgraphify\b[^\n]*\b{op}\b", blob) or re.search(
            rf"\$g\s+{op}\b", blob
        ):
            found.add(op)
    return [op for op in GRAPHIFY_OPS if op in found]


def mean(values: list[float]) -> float | None:
    """Return the arithmetic mean or None.

    Args:
        values (list[float]): Samples.

    Returns:
        float | None: Mean.
    """
    if not values:
        return None
    return sum(values) / len(values)


def _numeric_metric(value: Any) -> float | None:
    """Return a numeric metric, or None when the value is unmeasured.

    Args:
        value (Any): Candidate metric.

    Returns:
        float | None: Numeric value, or None when the metric is missing or
        recorded as a non-numeric status such as ``NOT_MEASURABLE``.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def summarize_scores(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate diagnostic scores by split.

    Args:
        rows (list[Mapping[str, Any]]): Per-case scores.

    Returns:
        dict[str, Any]: Split summaries.
    """
    out: dict[str, Any] = {}
    for split in ("all", "tuning", "held_out"):
        subset = [
            row
            for row in rows
            if split == "all" or row.get("split") == split
        ]
        impact_p = [
            float(row["impact"]["precision"])
            for row in subset
            if isinstance(row.get("impact"), Mapping)
            and row["impact"].get("precision") is not None
        ]
        impact_r = [
            float(row["impact"]["recall"])
            for row in subset
            if isinstance(row.get("impact"), Mapping)
            and row["impact"].get("recall") is not None
        ]
        impact_f1 = [
            float(row["impact"]["f1"])
            for row in subset
            if isinstance(row.get("impact"), Mapping) and row["impact"].get("f1") is not None
        ]
        dep_f1 = [
            float(row["dependencies"]["f1"])
            for row in subset
            if isinstance(row.get("dependencies"), Mapping)
            and row["dependencies"].get("f1") is not None
        ]
        pair_f1 = [
            float(row["file_pair_dependencies"]["f1"])
            for row in subset
            if isinstance(row.get("file_pair_dependencies"), Mapping)
            and row["file_pair_dependencies"].get("f1") is not None
        ]
        pair_p = [
            float(row["file_pair_dependencies"]["precision"])
            for row in subset
            if isinstance(row.get("file_pair_dependencies"), Mapping)
            and row["file_pair_dependencies"].get("precision") is not None
        ]
        pair_r = [
            float(row["file_pair_dependencies"]["recall"])
            for row in subset
            if isinstance(row.get("file_pair_dependencies"), Mapping)
            and row["file_pair_dependencies"].get("recall") is not None
        ]
        turns = [
            float(row["num_turns"])
            for row in subset
            if row.get("num_turns") is not None
        ]
        coverage = [
            float(row["key_fact_coverage"])
            for row in subset
            if row.get("key_fact_coverage") is not None
        ]
        correctness = [
            float(row["answer_correctness"])
            for row in subset
            if row.get("answer_correctness") is not None
        ]
        grounding = [
            float(row["citation_grounding"])
            for row in subset
            if row.get("citation_grounding") is not None
        ]
        costs = [
            numeric
            for row in subset
            if (numeric := _numeric_metric(row.get("total_cost_usd"))) is not None
        ]
        latency = [
            float(row["elapsed_ms"])
            for row in subset
            if row.get("elapsed_ms") is not None
        ]
        tokens = []
        for row in subset:
            usage = row.get("usage") or {}
            if usage.get("input_tokens") is None and usage.get("output_tokens") is None:
                continue
            tokens.append(
                float(usage.get("input_tokens") or 0)
                + float(usage.get("output_tokens") or 0)
                + float(usage.get("cache_read_input_tokens") or 0)
                + float(usage.get("cache_creation_input_tokens") or 0)
            )
        graphify_used_n = sum(1 for row in subset if row.get("graphify_used"))
        out[split] = {
            "n_cases": len(subset),
            "mean_impact_precision": mean(impact_p),
            "mean_impact_recall": mean(impact_r),
            "mean_impact_f1": mean(impact_f1),
            "mean_dependency_f1": mean(dep_f1),
            "mean_file_pair_precision": mean(pair_p),
            "mean_file_pair_recall": mean(pair_r),
            "mean_file_pair_f1": mean(pair_f1),
            "mean_turns": mean(turns),
            "mean_key_fact_coverage": mean(coverage),
            "mean_answer_correctness": mean(correctness),
            "mean_citation_grounding": mean(grounding),
            "mean_false_positives": mean(
                [float(len(row.get("false_positives") or [])) for row in subset]
            ),
            "mean_tokens": mean(tokens),
            "mean_latency_ms": mean(latency),
            "mean_cost_usd": mean(costs),
            "graphify_used_cases": graphify_used_n,
        }
    return out


def fmt(value: Any) -> str:
    """Format a metric for HTML.

    Args:
        value (Any): Metric value.

    Returns:
        str: Display text.
    """
    if value is None:
        return "UNKNOWN"
    if isinstance(value, float):
        return f"{value:.3f}"
    return html.escape(str(value))


HISTORICAL_DASHBOARD_SHA256 = (
    "0baa1ae7fd0644d4a4520a2a638087a7cc353455152dcfb7a59a6c2a59957309"
)


def archive_previous_reports() -> dict[str, Any]:
    """Archive the current canonical and t175u dashboards without rewriting scores.

    Returns:
        dict[str, Any]: Archive record.
    """
    existing = sorted(HISTORY.glob("733-t177u-prearchive-*/comparative_dashboard.html"))
    if existing and sha256_file(existing[0]) == HISTORICAL_DASHBOARD_SHA256:
        dest = existing[0].parent
        archived = {
            "canonical": {
                "path": str(existing[0].relative_to(DELIVERABLE)),
                "sha256": sha256_file(existing[0]),
            }
        }
        t175u_copy = dest / "t175u_comparative_dashboard.html"
        if t175u_copy.is_file():
            archived["t175u"] = {
                "path": str(t175u_copy.relative_to(DELIVERABLE)),
                "sha256": sha256_file(t175u_copy),
            }
        return {"dir": dest.name, "files": archived, "reused": True}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = HISTORY / f"733-t177u-prearchive-{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    archived = {}
    if CANONICAL.is_file():
        target = dest / "comparative_dashboard.html"
        if sha256_file(CANONICAL) != HISTORICAL_DASHBOARD_SHA256:
            raise RuntimeError(
                "canonical dashboard is not the historical snapshot; refusing to archive"
            )
        shutil.copy2(CANONICAL, target)
        archived["canonical"] = {
            "path": str(target.relative_to(DELIVERABLE)),
            "sha256": sha256_file(target),
        }
    if T175U_HTML.is_file():
        target = dest / "t175u_comparative_dashboard.html"
        shutil.copy2(T175U_HTML, target)
        archived["t175u"] = {
            "path": str(target.relative_to(DELIVERABLE)),
            "sha256": sha256_file(target),
        }
    index_path = HISTORY / "index.json"
    index = load_json(index_path) if index_path.is_file() else {"runs": []}
    runs = list(index.get("runs") or [])
    runs.append(
        {
            "path": f"history/previous_runs/{dest.name}",
            "run_id": dest.name,
        }
    )
    index["runs"] = runs
    index["note"] = (
        "Historical snapshots are preserved. Current metrics are not substituted "
        "with historical scores."
    )
    dump_json(index_path, index)
    dump_json(dest / "archive_manifest.json", {"archived_at": utc_now(), "files": archived})
    return {"dir": dest.name, "files": archived}


def render_dashboard(
    audit: Mapping[str, Any],
    n0: Mapping[str, Any],
    n1: Mapping[str, Any],
    archive: Mapping[str, Any],
) -> str:
    """Render the single active comparative dashboard.

    Args:
        audit (Mapping[str, Any]): Audit payload.
        n0 (Mapping[str, Any]): N0 scores.
        n1 (Mapping[str, Any]): N1 scores.
        archive (Mapping[str, Any]): Archive record.

    Returns:
        str: HTML document.
    """
    n0s = n0.get("summary", {}).get("held_out") or n0.get("summary", {}).get("all") or {}
    n1s = n1.get("summary", {}).get("held_out") or n1.get("summary", {}).get("all") or {}
    n0_all = n0.get("summary", {}).get("all") or {}
    n1_all = n1.get("summary", {}).get("all") or {}
    delta_cov = None
    if n1_all.get("mean_key_fact_coverage") is not None and n0_all.get(
        "mean_key_fact_coverage"
    ) is not None:
        delta_cov = float(n1_all["mean_key_fact_coverage"]) - float(
            n0_all["mean_key_fact_coverage"]
        )
    delta_f1 = None
    if n1_all.get("mean_impact_f1") is not None and n0_all.get("mean_impact_f1") is not None:
        delta_f1 = float(n1_all["mean_impact_f1"]) - float(n0_all["mean_impact_f1"])
    rec_n1 = "DEFER"
    if (
        n1_all.get("graphify_used_cases") == n1_all.get("n_cases")
        and delta_cov is not None
        and delta_cov > 0.05
        and (delta_f1 is None or delta_f1 >= 0)
    ):
        rec_n1 = "ADOPT"
    elif n1_all.get("graphify_used_cases") and (
        (delta_cov is not None and delta_cov > 0)
        or (delta_f1 is not None and delta_f1 > 0)
    ):
        rec_n1 = "IMPROVE"
    official = audit.get("official_erpnext_benchmark") or {}
    contract = load_json(T170U_CONTRACT) if T170U_CONTRACT.is_file() else {}
    native_oas = (
        ((contract.get("contract_classification") or {}).get("controlled") or {}).get(
            "native_oasdiff"
        )
        or {}
    )
    rows_html = []
    n0_cases = {row["case_id"]: row for row in n0.get("cases") or []}
    n1_cases = {row["case_id"]: row for row in n1.get("cases") or []}
    for case_id in sorted(set(n0_cases) | set(n1_cases)):
        left = n0_cases.get(case_id) or {}
        right = n1_cases.get(case_id) or {}
        rows_html.append(
            "<tr>"
            f"<td>{html.escape(case_id)}</td>"
            f"<td>{html.escape(str(left.get('split') or right.get('split') or ''))}</td>"
            f"<td>{fmt(left.get('key_fact_coverage'))}</td>"
            f"<td>{fmt(right.get('key_fact_coverage'))}</td>"
            f"<td>{fmt((left.get('impact') or {}).get('f1'))}</td>"
            f"<td>{fmt((right.get('impact') or {}).get('f1'))}</td>"
            f"<td>{fmt((left.get('file_pair_dependencies') or {}).get('f1'))}</td>"
            f"<td>{fmt((right.get('file_pair_dependencies') or {}).get('f1'))}</td>"
            f"<td>{'yes' if right.get('graphify_used') else 'no'}</td>"
            f"<td>{html.escape(', '.join(right.get('graphify_ops') or []))}</td>"
            f"<td>{html.escape(', '.join(right.get('tool_names') or []))}</td>"
            "</tr>"
        )
    shop = audit.get("shopnova") or {}
    erp = audit.get("erpnext") or {}
    fr = audit.get("frappe") or {}
    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <title>#733 t177u comparative dashboard</title>
  <style>
    body {{ font-family: sans-serif; margin: 24px; color: #111; }}
    nav button {{ margin-right: 8px; }}
    .tab {{ display: none; }}
    .tab.active {{ display: block; }}
    table {{ border-collapse: collapse; width: 100%; margin: 12px 0; }}
    th, td {{ border: 1px solid #ccc; padding: 6px; text-align: left; vertical-align: top; }}
    .card {{ display: inline-block; border: 1px solid #ccc; padding: 12px; margin: 6px; min-width: 180px; }}
    .note {{ color: #444; }}
  </style>
</head>
<body>
  <h1>#733 comparative dashboard — t177u</h1>
  <p class="note">DIAGNOSTIC. Not acceptance-grade. Labels remain draft / unapproved / not dual-reviewed.
  Official ERPNext six-question benchmark: methodology-inspired replication, not an official reproduction.
  Archived previous reports: {html.escape(str(archive.get("dir")))}.</p>
  <nav>
    <button onclick="show('exec')">Executive Summary</button>
    <button onclick="show('official')">Official Benchmark</button>
    <button onclick="show('native')">Native Graphify vs Agent</button>
    <button onclick="show('kernector')">Kernector RAG vs RAG+Graphify</button>
    <button onclick="show('framework')">Framework Coverage</button>
    <button onclick="show('cases')">Case Evidence and Traces</button>
    <button onclick="show('arch')">Architecture Recommendations</button>
    <button onclick="show('limits')">Limitations</button>
  </nav>
  <section id="exec" class="tab active">
    <h2>Executive Summary</h2>
    <div class="card">N0 held-out key-fact coverage<br><strong>{fmt(n0s.get("mean_key_fact_coverage"))}</strong></div>
    <div class="card">N1 held-out key-fact coverage<br><strong>{fmt(n1s.get("mean_key_fact_coverage"))}</strong></div>
    <div class="card">N1 Graphify-used cases<br><strong>{fmt(n1_all.get("graphify_used_cases"))}/{fmt(n1_all.get("n_cases"))}</strong></div>
    <div class="card">K0 Hybrid RAG<br><strong>BLOCKED</strong></div>
    <div class="card">K1 Hybrid RAG + Graphify<br><strong>BLOCKED</strong></div>
    <div class="card">Official ERPNext reproduction<br><strong>BLOCKED</strong></div>
    <p>Incremental N1−N0 key-fact coverage (all cases): {fmt(delta_cov)}</p>
    <p>Incremental N1−N0 impact F1 (all cases): {fmt(delta_f1)}</p>
    <p>Native Graphify recommendation: <strong>{rec_n1}</strong>. Kernector Hybrid RAG: <strong>DEFER</strong>.</p>
    <p>Requested turn cap was 14. Actual mean turns: N0 {fmt(n0_all.get("mean_turns"))}, N1 {fmt(n1_all.get("mean_turns"))}.</p>
  </section>
  <section id="official" class="tab">
    <h2>Official Graphify ERPNext benchmark</h2>
    <p>Status: <strong>{html.escape(str(official.get("label")))}</strong></p>
    <p>Official reproduction: {html.escape(str(official.get("official_reproduction")))}</p>
    <ul>
      {''.join(f'<li>{html.escape(item)}</li>' for item in official.get("blockers") or [])}
    </ul>
    <p>Published claimed scores are marketing/benchmark claims and are not measured Kernector results.</p>
  </section>
  <section id="native" class="tab">
    <h2>Native coding agent vs native Graphify</h2>
    <table>
      <tr><th>Config</th><th>Key-fact coverage</th><th>Impact P</th><th>Impact R</th><th>Impact F1</th><th>File-pair dep F1</th><th>Kind-exact dep F1</th><th>Correctness</th><th>Citation grounding</th><th>FP mean</th><th>Tokens</th><th>Latency ms</th><th>Cost USD</th><th>Turns</th></tr>
      <tr><td>N0 all</td><td>{fmt(n0_all.get("mean_key_fact_coverage"))}</td><td>{fmt(n0_all.get("mean_impact_precision"))}</td><td>{fmt(n0_all.get("mean_impact_recall"))}</td><td>{fmt(n0_all.get("mean_impact_f1"))}</td><td>{fmt(n0_all.get("mean_file_pair_f1"))}</td><td>{fmt(n0_all.get("mean_dependency_f1"))}</td><td>{fmt(n0_all.get("mean_answer_correctness"))}</td><td>{fmt(n0_all.get("mean_citation_grounding"))}</td><td>{fmt(n0_all.get("mean_false_positives"))}</td><td>{fmt(n0_all.get("mean_tokens"))}</td><td>{fmt(n0_all.get("mean_latency_ms"))}</td><td>{fmt(n0_all.get("mean_cost_usd"))}</td><td>{fmt(n0_all.get("mean_turns"))}</td></tr>
      <tr><td>N1 all</td><td>{fmt(n1_all.get("mean_key_fact_coverage"))}</td><td>{fmt(n1_all.get("mean_impact_precision"))}</td><td>{fmt(n1_all.get("mean_impact_recall"))}</td><td>{fmt(n1_all.get("mean_impact_f1"))}</td><td>{fmt(n1_all.get("mean_file_pair_f1"))}</td><td>{fmt(n1_all.get("mean_dependency_f1"))}</td><td>{fmt(n1_all.get("mean_answer_correctness"))}</td><td>{fmt(n1_all.get("mean_citation_grounding"))}</td><td>{fmt(n1_all.get("mean_false_positives"))}</td><td>{fmt(n1_all.get("mean_tokens"))}</td><td>{fmt(n1_all.get("mean_latency_ms"))}</td><td>{fmt(n1_all.get("mean_cost_usd"))}</td><td>{fmt(n1_all.get("mean_turns"))}</td></tr>
      <tr><td>N0 held-out</td><td>{fmt(n0s.get("mean_key_fact_coverage"))}</td><td>{fmt(n0s.get("mean_impact_precision"))}</td><td>{fmt(n0s.get("mean_impact_recall"))}</td><td>{fmt(n0s.get("mean_impact_f1"))}</td><td>{fmt(n0s.get("mean_file_pair_f1"))}</td><td>{fmt(n0s.get("mean_dependency_f1"))}</td><td>{fmt(n0s.get("mean_answer_correctness"))}</td><td>{fmt(n0s.get("mean_citation_grounding"))}</td><td>{fmt(n0s.get("mean_false_positives"))}</td><td>{fmt(n0s.get("mean_tokens"))}</td><td>{fmt(n0s.get("mean_latency_ms"))}</td><td>{fmt(n0s.get("mean_cost_usd"))}</td><td>{fmt(n0s.get("mean_turns"))}</td></tr>
      <tr><td>N1 held-out</td><td>{fmt(n1s.get("mean_key_fact_coverage"))}</td><td>{fmt(n1s.get("mean_impact_precision"))}</td><td>{fmt(n1s.get("mean_impact_recall"))}</td><td>{fmt(n1s.get("mean_impact_f1"))}</td><td>{fmt(n1s.get("mean_file_pair_f1"))}</td><td>{fmt(n1s.get("mean_dependency_f1"))}</td><td>{fmt(n1s.get("mean_answer_correctness"))}</td><td>{fmt(n1s.get("mean_citation_grounding"))}</td><td>{fmt(n1s.get("mean_false_positives"))}</td><td>{fmt(n1s.get("mean_tokens"))}</td><td>{fmt(n1s.get("mean_latency_ms"))}</td><td>{fmt(n1s.get("mean_cost_usd"))}</td><td>{fmt(n1s.get("mean_turns"))}</td></tr>
    </table>
    <p>N1 is valid only where tool traces show Graphify CLI use. File retrieval alone is not treated as Graphify value.</p>
  </section>
  <section id="kernector" class="tab">
    <h2>Kernector Hybrid RAG vs RAG + Graphify</h2>
    <p>K0 and K1 are BLOCKED. Lexical retrieval was not substituted for Hybrid RAG.</p>
    <pre>{html.escape(json.dumps(audit.get("hybrid_rag") or {{}}, indent=2))}</pre>
    <p>Native vs integrated Graphify: N1 used the official CLI workflow. G1/G7 remain Kernector evaluation variants from archived t170u/t175u file-retrieval runs and are not mixed into these N0/N1 scores.</p>
    <pre>{html.escape(json.dumps(audit.get("g1_g7_vs_native") or {{}}, indent=2))}</pre>
  </section>
  <section id="framework" class="tab">
    <h2>Framework relationship coverage</h2>
    <table>
      <tr><th>Graph</th><th>Nodes</th><th>Doctype JSON in snapshot</th><th>Doctype JSON in graph</th><th>Cross-file edges</th><th>JS↔Python edges</th><th>hooks incident edges</th></tr>
      <tr><td>ShopNova</td><td>{fmt(shop.get("nodes"))}</td><td>{fmt(shop.get("snapshot_doctype_json_files"))}</td><td>{fmt(shop.get("doctype_json_files_in_graph"))}</td><td>{fmt(shop.get("cross_file_edges"))}</td><td>{fmt(shop.get("js_python_edges"))}</td><td>{fmt(shop.get("hooks_incident_edges"))}</td></tr>
      <tr><td>ERPNext</td><td>{fmt(erp.get("nodes"))}</td><td>{fmt(erp.get("snapshot_doctype_json_files"))}</td><td>{fmt(erp.get("doctype_json_files_in_graph"))}</td><td>{fmt(erp.get("cross_file_edges"))}</td><td>{fmt(erp.get("js_python_edges"))}</td><td>{fmt(erp.get("hooks_incident_edges"))}</td></tr>
      <tr><td>Frappe</td><td>{fmt(fr.get("nodes"))}</td><td>{fmt(fr.get("snapshot_doctype_json_files"))}</td><td>{fmt(fr.get("doctype_json_files_in_graph"))}</td><td>{fmt(fr.get("cross_file_edges"))}</td><td>{fmt(fr.get("js_python_edges"))}</td><td>{fmt(fr.get("hooks_incident_edges"))}</td></tr>
    </table>
    <p>DocType JSON decline probe: {html.escape(json.dumps(audit.get("extract_json_doctype_probe") or {{}}, sort_keys=True))}</p>
    <p>Cross-repository relationships are queried as three separate graphs. Native merge-graphs exists; Kernector G1 unions three queries.</p>
  </section>
  <section id="cases" class="tab">
    <h2>Case-level evidence</h2>
    <table>
      <tr><th>Case</th><th>Split</th><th>N0 coverage</th><th>N1 coverage</th><th>N0 impact F1</th><th>N1 impact F1</th><th>N0 file-pair F1</th><th>N1 file-pair F1</th><th>N1 Graphify used</th><th>N1 Graphify ops</th><th>N1 tools</th></tr>
      {''.join(rows_html)}
    </table>
    <p>Full traces: runs/exploratory/t177u/n0_sessions.json, n1_sessions.json, native_cli_traces.json.</p>
  </section>
  <section id="arch" class="tab">
    <h2>Architecture recommendations</h2>
    <ul>
      <li>Native Graphify in the coding-agent loop: <strong>{rec_n1}</strong></li>
      <li>Kernector Hybrid RAG (K0): <strong>DEFER</strong> — blocked</li>
      <li>Kernector Hybrid RAG + integrated Graphify (K1): <strong>DEFER</strong> — blocked</li>
      <li>Framework DocType JSON / hooks / JS-to-Python: <strong>IMPROVE</strong> only as evaluation enrichment; native Graphify declines data JSON by design</li>
      <li>Production Graphify implementation: <strong>REJECT</strong> for this ticket</li>
      <li>Official ERPNext claimed 82.0% vs 70.8%: not used as a Kernector decision input</li>
    </ul>
    <p>Preserved oasdiff findings (not rerun): native accuracy {fmt(native_oas.get("accuracy"))}, F1 {fmt(native_oas.get("f1"))}.</p>
  </section>
  <section id="limits" class="tab">
    <h2>Limitations</h2>
    <ul>
      <li>Diagnostic only; acceptance_grade false; Ground Truth remains draft.</li>
      <li>Official six ERPNext questions and Kimi judge were unavailable.</li>
      <li>Answer correctness is GT-aligned required-impact recovery, not a dual-reviewed human grade.</li>
      <li>Key-fact coverage is diagnostic path mention against draft GT, not official Kimi partial-credit grading.</li>
      <li>Kind-exact dependency F1 requires the draft GT relationship labels; file-pair F1 is the relationship metric that ignores invented kind strings.</li>
      <li>Empty required-impact gold stays unscored for impact P/R/F1.</li>
      <li>Token totals include cache read and cache creation tokens.</li>
      <li>The requested 14-turn cap was not enforced by the Claude CLI; actual turns are reported.</li>
      <li>K0/K1 blocked; no lexical substitute.</li>
      <li>Held-out cases were scored after the run and were not used for tuning.</li>
      <li>Historical t170u/t175u retrieval scores are archived separately and not mixed into N0/N1.</li>
      <li>Installed Graphify is 0.9.130 from PyPI graphifyy; skill is packaged but not installed into Cursor.</li>
      <li>Native Graphify declines DocType/data JSON; ShopNova hooks remain isolated; JS-to-Python edges are absent on ShopNova.</li>
    </ul>
  </section>
  <script>
    function show(id) {{
      document.querySelectorAll('.tab').forEach(el => el.classList.remove('active'));
      document.getElementById(id).classList.add('active');
    }}
  </script>
</body>
</html>
"""
    if "/Users/" in html_doc:
        raise RuntimeError("dashboard contains workstation paths")
    return html_doc


def rebuild_sessions_from_streams(config_id: str) -> dict[str, Any]:
    """Rebuild scored session evidence from completed Claude streams.

    Args:
        config_id (str): N0 or N1.

    Returns:
        dict[str, Any]: Session payload.

    Raises:
        SystemExit: If any case stream is missing or invalid.
    """
    rows = []
    for case in load_cases():
        session = session_from_stream(config_id, case)
        if session is None:
            raise SystemExit(f"{config_id} stream missing for {case['case_id']}")
        rows.append(session)
    payload = {
        "run_id": "t177u",
        "config_id": config_id,
        "generated_at": utc_now(),
        "model": MODEL,
        "max_turns_requested": MAX_TURNS,
        "acceptance_grade": False,
        "complete": True,
        "cases": rows,
    }
    invalid = [
        str(row.get("case_id"))
        for row in rows
        if not session_is_valid(config_id, row)
    ]
    if invalid or len(rows) != 30:
        raise SystemExit(f"{config_id} rebuilt sessions invalid: {invalid}")
    dump_json(RUN_DIR / f"{config_id.lower()}_sessions.json", payload)
    return payload


def score_and_report() -> dict[str, Any]:
    """Score completed sessions and write the active dashboard.

    Returns:
        dict[str, Any]: Summary payload.
    """
    audit = load_json(RUN_DIR / "audit.json")
    n0_sessions = rebuild_sessions_from_streams("N0")
    n1_sessions = rebuild_sessions_from_streams("N1")
    for config_id, sessions in (("N0", n0_sessions), ("N1", n1_sessions)):
        invalid = [
            str(row.get("case_id"))
            for row in sessions.get("cases") or []
            if not session_is_valid(config_id, row)
        ]
        if invalid or len(sessions.get("cases") or []) != 30:
            raise SystemExit(f"{config_id} sessions incomplete or invalid: {invalid}")
    n0 = score_sessions("N0", n0_sessions)
    n1 = score_sessions("N1", n1_sessions)
    dump_json(RUN_DIR / "n0_scores.json", n0)
    dump_json(RUN_DIR / "n1_scores.json", n1)
    archive = archive_previous_reports()
    html_doc = render_dashboard(audit, n0, n1, archive)
    CANONICAL.write_text(html_doc, encoding="utf-8")
    (RUN_DIR / "comparative_dashboard.html").write_text(html_doc, encoding="utf-8")
    k_blocked = {
        "K0": {
            "status": "BLOCKED",
            "reason": "Actual Kernector Hybrid RAG cannot run on snapshot-bound prospective cases.",
        },
        "K1": {
            "status": "BLOCKED",
            "reason": "K1 requires actual Hybrid RAG plus integrated Graphify; Hybrid RAG is blocked.",
        },
    }
    dump_json(RUN_DIR / "k0_k1_blocked.json", k_blocked)
    summary = {
        "run_id": "t177u",
        "generated_at": utc_now(),
        "acceptance_grade": False,
        "approval_status": "draft",
        "dashboard": "data/eval/spikes/734/deliverables/733/comparative_dashboard.html",
        "archive": archive,
        "official_benchmark": official_benchmark_status(),
        "n0": n0.get("summary"),
        "n1": n1.get("summary"),
        "k0": k_blocked["K0"],
        "k1": k_blocked["K1"],
        "oasdiff_rerun": False,
        "graph_rebuild": False,
    }
    dump_json(RUN_DIR / "summary.json", summary)
    index_path = HISTORY / "index.json"
    if index_path.is_file():
        index = load_json(index_path)
        index["current_run_id"] = "t177u"
        dump_json(index_path, index)
    return summary


def main() -> None:
    """Run one t177u evaluation stage.

    Raises:
        SystemExit: If a required artifact is missing.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--stage",
        choices=("audit", "native-cli", "n0", "n1", "score", "all"),
        default="all",
    )
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    AGENT_CWD.mkdir(parents=True, exist_ok=True)
    if args.stage in {"audit", "all"}:
        collect_audit()
    if args.stage in {"native-cli", "all"}:
        collect_native_cli_traces()
    if args.stage in {"n0", "all"}:
        run_agents("N0", workers=args.workers)
    if args.stage in {"n1", "all"}:
        run_agents("N1", workers=args.workers)
    if args.stage in {"score", "all"}:
        if not (RUN_DIR / "n0_sessions.json").is_file() or not (
            RUN_DIR / "n1_sessions.json"
        ).is_file():
            raise SystemExit("N0/N1 sessions missing")
        print(json.dumps(score_and_report(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
