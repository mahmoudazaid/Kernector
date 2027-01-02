#!/usr/bin/env python3
"""t193u native-agent competitive benchmark for #733.

Evaluation-only. Reuses ShopNova snapshots, prospective v2 cases, API contract
pairs, and t177u scoring. Does not rebuild Graphify indexes, modify Ground
Truth, freeze labels, change production mappers, or simulate Claude Code or
Cursor as native execution.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping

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
    graphify_used,
    is_rate_limited,
    load_cases,
    parse_stream,
    redact,
    score_sessions,
    utc_now,
)

RUN_DIR = SPIKE_EVAL / "deliverables" / "733" / "runs" / "exploratory" / "t193u"
DELIVERABLE = SPIKE_EVAL / "deliverables" / "733"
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
OPENAPI_ROOT = EVAL_ROOT / "datasets" / "openapi" / "v1"
API_MANIFEST = OPENAPI_ROOT / "manifest.json"
API_GT = EVAL_ROOT / "benchmarks" / "api_contract" / "v1" / "ground_truth.json"
SHOPNOVA_META = EVAL_ROOT / "datasets" / "shopnova" / "v1" / "dataset_meta.json"
CASES_PATH = EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "cases.json"
GT_PATH = EVAL_ROOT / "benchmarks" / "code_dependencies" / "v2" / "ground_truth.json"
MODEL = "claude-opus-5-6"
MAX_TURNS = 14
TIMEOUT_S = 420
OASDIFF_IMAGE = "tufin/oasdiff:v1.44.0"
# Declared before any t193u session. Same diagnostic subset as t185u.
PREDECLARED_CODE_CASES = ("PROS-001", "PROS-004", "PROS-008", "PROS-009", "PROS-012")
PREDECLARED_API_PAIRS = (
    "openai-a27cad2f-d9c3021a",
    "openai-45a7d3cc-5b2ca280",
)
LEAK_MARKERS = (
    "ground_truth",
    "expected_breaking",
    "expected_impacted",
    "prospective_impact_gold",
    "acceptance_grade",
)
ATLASSIAN_MCP_URL = "https://mcp.atlassian.com/v2/mcp"
MCP_CONFIG_DIR = Path("/tmp/t193u_mcp")
CURSOR_MODEL = "claude-opus-5-thinking-high"
HISTORICAL_DIR_NAME = "historical_pre_mcp_resume"
UNAUTHORIZED_N5_DIR_NAME = "historical_n5_unauthorized_dc_mcp"
CORPORATE_JIRA_HOST = "portail.agir.orange.com"
CURSOR_WORK_ROOT = SPIKE_EVAL / ".run" / "t193u_cursor"

CONFIGS: dict[str, dict[str, Any]] = {
    "N1": {
        "name": "Claude Code native retrieval and file exploration",
        "agent": "Claude Code",
        "tools": ("Read", "Grep", "Glob"),
        "permission_mode": "dontAsk",
        "graphify": False,
        "oasdiff": False,
        "jira_mcp": False,
        "kernector_mcp": False,
    },
    "N2": {
        "name": "Claude Code native retrieval + Jira/Confluence MCP + oasdiff",
        "agent": "Claude Code",
        "tools": ("Read", "Grep", "Glob", "Bash"),
        "permission_mode": "auto",
        "graphify": False,
        "oasdiff": True,
        "jira_mcp": True,
        "kernector_mcp": False,
    },
    "N3": {
        "name": "Claude Code native retrieval + Graphify + Jira/Confluence MCP + oasdiff",
        "agent": "Claude Code",
        "tools": ("Read", "Grep", "Glob", "Bash"),
        "permission_mode": "auto",
        "graphify": True,
        "oasdiff": True,
        "jira_mcp": True,
        "kernector_mcp": False,
    },
    "N4": {
        "name": "Claude Code native retrieval + Kernector MCP",
        "agent": "Claude Code",
        "tools": ("Read", "Grep", "Glob"),
        "permission_mode": "dontAsk",
        "graphify": False,
        "oasdiff": False,
        "jira_mcp": False,
        "kernector_mcp": True,
    },
    "N5": {
        "name": "Cursor native retrieval + Jira/Confluence MCP + oasdiff",
        "agent": "Cursor",
        "tools": (),
        "permission_mode": "",
        "graphify": False,
        "oasdiff": True,
        "jira_mcp": True,
        "kernector_mcp": False,
    },
    "N6": {
        "name": "Cursor native retrieval + Kernector MCP",
        "agent": "Cursor",
        "tools": (),
        "permission_mode": "",
        "graphify": False,
        "oasdiff": False,
        "jira_mcp": False,
        "kernector_mcp": True,
    },
}


def _run(
    cmd: list[str], *, timeout: int = 20, cwd: str | Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a command and capture text output.

    Args:
        cmd (list[str]): Command argv.
        timeout (int): Seconds before abort.
        cwd (str | Path | None): Optional working directory.

    Returns:
        subprocess.CompletedProcess[str]: Completed process.
    """
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        cwd=None if cwd is None else str(cwd),
    )


def _which(name: str) -> str | None:
    """Return an executable path if present on PATH.

    Args:
        name (str): Binary name.

    Returns:
        str | None: Absolute path or None.
    """
    return shutil.which(name)


def _claude_auth() -> dict[str, Any]:
    """Probe Claude Code login without printing secrets.

    Returns:
        dict[str, Any]: Auth probe.
    """
    claude = _which("claude")
    if not claude:
        return {"installed": False, "logged_in": False, "blocker": "claude CLI missing"}
    version = _run([claude, "--version"]).stdout.strip()
    status = _run([claude, "auth", "status"])
    payload: dict[str, Any] = {
        "installed": True,
        "path": claude,
        "version": version,
        "logged_in": False,
    }
    try:
        auth = json.loads(status.stdout or "{}")
    except json.JSONDecodeError:
        payload["blocker"] = "claude auth status unreadable"
        return payload
    payload["logged_in"] = bool(auth.get("loggedIn"))
    payload["auth_method"] = auth.get("authMethod")
    payload["subscription_type"] = auth.get("subscriptionType")
    payload["plan_tier"] = auth.get("planTier")
    if not payload["logged_in"]:
        payload["blocker"] = "Claude Code is not logged in"
    return payload


def _cursor_auth() -> dict[str, Any]:
    """Probe Cursor Agent CLI login without using this evaluation session.

    Returns:
        dict[str, Any]: Auth probe.
    """
    agent = _which("agent") or _which("cursor-agent")
    payload: dict[str, Any] = {
        "installed": bool(agent),
        "path": agent,
        "logged_in": False,
        "api_key_set": bool(os.environ.get("CURSOR_API_KEY")),
    }
    if not agent:
        payload["blocker"] = "Cursor Agent CLI missing"
        return payload
    version = _run([agent, "--version"]).stdout.strip() or _run(
        [agent, "version"]
    ).stdout.strip()
    status = _run([agent, "status"])
    text = (status.stdout or "") + (status.stderr or "")
    payload["version"] = version
    payload["status_text"] = text.strip()[:300]
    logged_in = "logged in" in text.lower() and "not logged in" not in text.lower()
    payload["logged_in"] = logged_in
    if not logged_in and not payload["api_key_set"]:
        payload["blocker"] = (
            "Cursor Agent CLI is not logged in and CURSOR_API_KEY is unset"
        )
    return payload


def _mcp_list(binary: str | None, *, cwd: str | Path | None = None) -> str:
    """Return MCP list text for a CLI, redacted later by dump_json.

    Args:
        binary (str | None): CLI path.
        cwd (str | Path | None): Optional working directory.

    Returns:
        str: Combined stdout/stderr.
    """
    if not binary:
        return ""
    proc = _run([binary, "mcp", "list"], timeout=40, cwd=cwd)
    return ((proc.stdout or "") + (proc.stderr or "")).strip()[:2000]


def _line_ready(listing: str, prefix: str) -> bool:
    """Return whether a named MCP listing line is connected or ready.

    Args:
        listing (str): MCP list text.
        prefix (str): Server name prefix.

    Returns:
        bool: True when that server is connected or ready.
    """
    needle = prefix.lower()
    for raw in listing.splitlines():
        line = raw.strip().lower()
        if not line.startswith(needle):
            continue
        if "disabled" in line or "needsauth" in line or "requires_authentication" in line:
            return False
        return "connected" in line or "ready" in line
    return False


def _atlassian_connected(listing: str) -> bool:
    """Return whether official Atlassian Cloud MCP appears connected.

    Corporate Data Center `jira` MCP is ignored for this check.

    Args:
        listing (str): MCP list text.

    Returns:
        bool: True if official Atlassian MCP is connected or ready.
    """
    return _line_ready(listing, "atlassian")


def _jira_dc_enabled(listing: str) -> bool:
    """Return whether a local Jira Data Center MCP is enabled.

    Args:
        listing (str): MCP list text.

    Returns:
        bool: True when a `jira` MCP line is present and not disabled.
    """
    for raw in listing.splitlines():
        line = raw.strip().lower()
        if line.startswith("jira:") or line.startswith("jira "):
            return "disabled" not in line
    return CORPORATE_JIRA_HOST in listing.lower()


def _mcp_profile_token_configured() -> bool:
    """Return whether the repo MCP config has a Kernector Bearer header.

    Returns:
        bool: True when a non-empty Authorization header is present.
    """
    path = REPO / ".cursor" / "mcp.json"
    if not path.is_file():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    servers = payload.get("mcpServers") or payload
    kernector = servers.get("kernector") if isinstance(servers, Mapping) else None
    if not isinstance(kernector, Mapping):
        return False
    headers = kernector.get("headers") or {}
    if not isinstance(headers, Mapping):
        return False
    auth = str(headers.get("Authorization") or headers.get("authorization") or "")
    return bool(auth.strip())


def _write_private_json(path: Path, payload: Mapping[str, Any]) -> Path:
    """Write a JSON file readable only by the current user.

    Args:
        path (Path): Destination.
        payload (Mapping[str, Any]): JSON object.

    Returns:
        Path: Written path.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return path


def write_claude_mcp_configs() -> dict[str, Path]:
    """Write isolated Claude MCP configs for Atlassian and Kernector.

    Returns:
        dict[str, Path]: Config paths keyed by server name.
    """
    atlassian = _write_private_json(
        MCP_CONFIG_DIR / "atlassian.json",
        {"mcpServers": {"atlassian": {"type": "http", "url": ATLASSIAN_MCP_URL}}},
    )
    kernector_server: dict[str, Any] = {
        "type": "http",
        "url": "http://127.0.0.1:8100/mcp",
    }
    mcp_path = REPO / ".cursor" / "mcp.json"
    if mcp_path.is_file():
        payload = json.loads(mcp_path.read_text(encoding="utf-8"))
        servers = payload.get("mcpServers") or payload
        source = servers.get("kernector") if isinstance(servers, Mapping) else None
        if isinstance(source, Mapping) and isinstance(source.get("headers"), Mapping):
            kernector_server["headers"] = dict(source["headers"])
    kernector = _write_private_json(
        MCP_CONFIG_DIR / "kernector.json",
        {"mcpServers": {"kernector": kernector_server}},
    )
    return {"atlassian": atlassian, "kernector": kernector}


def _kernector_mcp(claude_listing: str = "", cursor_listing: str = "") -> dict[str, Any]:
    """Probe local Kernector MCP availability.

    Embedding credentials are recorded as a gap. Native N4/N6 execution
    requires a listening MCP plus a configured profile token.

    Args:
        claude_listing (str): Claude MCP list text.
        cursor_listing (str): Cursor MCP list text.

    Returns:
        dict[str, Any]: Probe result.
    """
    health = _run(
        ["curl", "-sS", "-m", "2", "http://127.0.0.1:8100/healthz"],
        timeout=5,
    )
    reachable = health.returncode == 0 and bool((health.stdout or "").strip())
    embedding_keys = [
        key
        for key in (
            "OPENROUTER_API_KEY",
            "OPENAI_API_KEY",
            "GEMINI_API_KEY",
        )
        if os.environ.get(key)
    ]
    env_file = REPO / ".env"
    env_embedding = False
    if env_file.is_file():
        text = env_file.read_text(encoding="utf-8")
        for line in text.splitlines():
            for key in (
                "OPENROUTER_API_KEY",
                "OPENAI_API_KEY",
                "GEMINI_API_KEY",
            ):
                prefix = f"{key}="
                if line.startswith(prefix) and line[len(prefix) :].strip():
                    env_embedding = True
    token = _mcp_profile_token_configured()
    claude_ready = _line_ready(claude_listing, "kernector")
    cursor_ready = _line_ready(cursor_listing, "kernector")
    blocker = None
    if not reachable:
        blocker = "Kernector MCP is not listening on 127.0.0.1:8100"
    elif not token:
        blocker = "No MCP profile Bearer token is configured for Claude Code or Cursor"
    elif not claude_ready and not cursor_ready:
        blocker = "Kernector MCP is not connected in Claude Code or Cursor"
    return {
        "reachable": reachable,
        "health_preview": (health.stdout or health.stderr or "")[:200],
        "embedding_env_keys": embedding_keys,
        "embedding_env_file": env_embedding,
        "embedding_gap": (not embedding_keys and not env_embedding),
        "profile_token_configured": token,
        "claude_connected": claude_ready,
        "cursor_connected": cursor_ready,
        "blocker": blocker,
    }


def probe_capabilities() -> dict[str, Any]:
    """Probe native agents, tools, datasets, and Ground Truth readiness.

    Returns:
        dict[str, Any]: Capability and readiness evidence.
    """
    claude = _claude_auth()
    cursor = _cursor_auth()
    claude_mcp = _mcp_list(_which("claude"))
    cursor_probe_dir = CURSOR_WORK_ROOT / "probe"
    cursor_probe_dir.mkdir(parents=True, exist_ok=True)
    cursor_mcp = _mcp_list(
        _which("agent") or _which("cursor-agent"), cwd=cursor_probe_dir
    )
    graphify_ok = GRAPHIFY.is_file()
    graphify_version = (
        _run([str(GRAPHIFY), "--version"]).stdout.strip() if graphify_ok else ""
    )
    docker = _which("docker")
    oasdiff_docker = False
    oasdiff_version = ""
    if docker:
        images = _run([docker, "images", "-q", OASDIFF_IMAGE])
        oasdiff_docker = bool((images.stdout or "").strip())
        if oasdiff_docker:
            ver = _run([docker, "run", "--rm", OASDIFF_IMAGE, "--version"], timeout=30)
            oasdiff_version = (ver.stdout or ver.stderr or "").strip()
    shopnova = json.loads(SHOPNOVA_META.read_text(encoding="utf-8"))
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    gt = json.loads(GT_PATH.read_text(encoding="utf-8"))
    api_gt = json.loads(API_GT.read_text(encoding="utf-8"))
    jira_claude = _atlassian_connected(claude_mcp)
    jira_cursor = _atlassian_connected(cursor_mcp)
    kernector = _kernector_mcp(claude_mcp, cursor_mcp)
    cursor_dc = _jira_dc_enabled(cursor_mcp)
    blockers = {
        "acceptance_gt": (
            "Prospective v2 Ground Truth is draft, not dual-reviewed, "
            "eligible_core=0, and acceptance_grade=false"
        ),
        "shopnova_hash": shopnova.get("integrity_status"),
        "n2_jira": None
        if jira_claude
        else (
            "Claude Code has no connected official Atlassian Cloud MCP. "
            "Corporate Jira Data Center MCP is not an approved ShopNova source."
        ),
        "n3_jira": None
        if jira_claude
        else "Same Jira/Confluence MCP blocker as N2",
        "n4": kernector.get("blocker"),
        "n5": (
            cursor.get("blocker")
            or (
                "Cursor Jira DC MCP is configured against a corporate host outside "
                "the approved ShopNova/OpenAPI corpus"
                if cursor_dc
                else (
                    None
                    if jira_cursor
                    else "Cursor official Atlassian Cloud MCP is not authenticated"
                )
            )
        ),
        "n6": cursor.get("blocker") or kernector.get("blocker"),
        "embedding": (
            "No OpenRouter/OpenAI/Gemini embedding credential is available"
            if kernector.get("embedding_gap")
            else None
        ),
        "confluence": "Confluence is unavailable on the authorized Jira Cloud site",
    }
    return {
        "probed_at": utc_now(),
        "claude": claude,
        "cursor": cursor,
        "claude_mcp_list": claude_mcp,
        "cursor_mcp_list": cursor_mcp,
        "jira_mcp_claude_connected": jira_claude,
        "jira_mcp_cursor_connected": jira_cursor,
        "jira_dc_cursor_enabled": cursor_dc,
        "graphify": {
            "installed": graphify_ok,
            "version": graphify_version,
            "shopnova_graph": SN_GRAPH.is_file(),
            "erpnext_graph": ERP_GRAPH.is_file(),
            "frappe_graph": FR_GRAPH.is_file(),
        },
        "oasdiff": {
            "path_binary": _which("oasdiff"),
            "docker_image": OASDIFF_IMAGE if oasdiff_docker else None,
            "version": oasdiff_version,
        },
        "kernector_mcp": kernector,
        "snapshots": {
            "shopnova": SN_SNAP.is_dir(),
            "erpnext": ERP_SNAP.is_dir(),
            "frappe": FR_SNAP.is_dir(),
            "openapi": OPENAPI_ROOT.is_dir(),
        },
        "ground_truth": {
            "shopnova_integrity_status": shopnova.get("integrity_status"),
            "shopnova_corpus_sha256": shopnova.get("corpus_sha256"),
            "v2_approval_status": cases.get("approval_status"),
            "v2_acceptance_grade": cases.get("acceptance_grade"),
            "v2_dual_reviewed": cases.get("dual_reviewed"),
            "v2_eligible_core_count": cases.get("eligible_core_count"),
            "v2_gt_approval_status": gt.get("approval_status"),
            "v2_gt_acceptance_grade": gt.get("acceptance_grade"),
            "api_gt_dual_reviewed": api_gt.get("dual_reviewed"),
            "api_gt_acceptance_grade": api_gt.get("acceptance_grade"),
            "acceptance_eligible": False,
        },
        "blockers": blockers,
        "official_docs": {
            "claude_code": "https://code.claude.com/docs/en/how-claude-code-works",
            "claude_mcp": "https://code.claude.com/docs/en/mcp",
            "cursor": "https://cursor.com/docs",
            "atlassian_rovo_mcp": "https://developer.atlassian.com/cloud/rovo-mcp/",
            "oasdiff": "https://github.com/oasdiff/oasdiff",
        },
    }


def write_subset_declaration() -> dict[str, Any]:
    """Freeze the diagnostic subset and evaluation criteria before execution.

    Returns:
        dict[str, Any]: Declaration payload.
    """
    payload = {
        "declared_at": utc_now(),
        "run_id": "t193u",
        "code_cases": list(PREDECLARED_CODE_CASES),
        "api_pairs": list(PREDECLARED_API_PAIRS),
        "warm_start_case": "PROS-001",
        "repeat_case": "PROS-001",
        "model": MODEL,
        "max_turns": MAX_TURNS,
        "timeout_s": TIMEOUT_S,
        "acceptance_grade": False,
        "criteria": {
            "impact": "t177u score_sessions overlap against draft v2 Ground Truth",
            "api": "boolean breaking-change match against single-author API GT",
            "native_execution": "genuine Claude Code or Cursor CLI only",
            "unavailable_metrics": "NOT_MEASURABLE",
        },
        "leakage_controls": [
            "agent cwd contains no Ground Truth files",
            "prompts contain queries and snapshot paths only",
            "scoring loads Ground Truth after the session",
        ],
    }
    dump_json(RUN_DIR / "subset_declaration.json", payload)
    return payload


def config_blockers(config_id: str, probe: Mapping[str, Any]) -> list[str]:
    """Return fail-closed blockers for one native configuration.

    Args:
        config_id (str): N1-N6.
        probe (Mapping[str, Any]): Capability probe.

    Returns:
        list[str]: Blocker messages.
    """
    spec = CONFIGS[config_id]
    blockers: list[str] = []
    if spec["agent"] == "Claude Code":
        claude = probe.get("claude") or {}
        if not claude.get("installed"):
            blockers.append("Claude Code CLI is not installed")
        elif not claude.get("logged_in"):
            blockers.append(str(claude.get("blocker") or "Claude Code is not logged in"))
    if spec["agent"] == "Cursor":
        cursor = probe.get("cursor") or {}
        if not cursor.get("logged_in") and not cursor.get("api_key_set"):
            blockers.append(
                str(
                    cursor.get("blocker")
                    or "Cursor Agent CLI is not authenticated for native execution"
                )
            )
        if spec["jira_mcp"]:
            listing = str(probe.get("cursor_mcp_list") or "")
            dc_enabled = probe.get("jira_dc_cursor_enabled")
            if dc_enabled is None:
                dc_enabled = _jira_dc_enabled(listing) or not listing
            if dc_enabled:
                blockers.append(
                    "Cursor Jira DC MCP is configured against a corporate host outside "
                    "the approved ShopNova/OpenAPI corpus; native Cursor execution is "
                    "fail-closed for unauthorized private-data processing"
                )
    if spec["jira_mcp"]:
        if spec["agent"] == "Claude Code" and not probe.get("jira_mcp_claude_connected"):
            blockers.append(str((probe.get("blockers") or {}).get("n2_jira")))
        if spec["agent"] == "Cursor" and not probe.get("jira_mcp_cursor_connected"):
            blockers.append(
                "Cursor Jira/Confluence MCP is not authenticated for native execution"
            )
    if spec["kernector_mcp"]:
        blocker = (probe.get("kernector_mcp") or {}).get("blocker")
        if blocker:
            blockers.append(str(blocker))
    if spec["graphify"] and not (probe.get("graphify") or {}).get("installed"):
        blockers.append("Graphify CLI is not installed")
    if spec["oasdiff"] and not (
        (probe.get("oasdiff") or {}).get("docker_image")
        or (probe.get("oasdiff") or {}).get("path_binary")
    ):
        blockers.append("oasdiff binary and Docker image are unavailable")
    return [item for item in blockers if item]


def _write_oasdiff_wrapper(work: Path) -> Path:
    """Write a local oasdiff wrapper that uses the ADR 0021 Docker pin.

    Args:
        work (Path): Isolated agent working directory.

    Returns:
        Path: Wrapper script path.
    """
    wrapper = work / "oasdiff"
    wrapper.write_text(
        "#!/bin/sh\n"
        f"exec docker run --rm -v \"$(pwd)\":/work -w /work {OASDIFF_IMAGE} \"$@\"\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    return wrapper


def agent_prompt(
    config_id: str,
    query: str,
    *,
    api_pair: Mapping[str, Any] | None = None,
    warm: bool = False,
) -> str:
    """Build a native-agent evaluation prompt without Ground Truth.

    Args:
        config_id (str): Native configuration id.
        query (str): Evaluation question.
        api_pair (Mapping[str, Any] | None): Optional OpenAPI pair paths.
        warm (bool): Whether this is a warm-start repeat.

    Returns:
        str: Prompt text.

    Raises:
        ValueError: If the prompt would leak Ground Truth markers.
    """
    spec = CONFIGS[config_id]
    sources = (
        f"- ShopNova snapshot: {SN_SNAP}\n"
        f"- ERPNext snapshot: {ERP_SNAP}\n"
        f"- Frappe snapshot: {FR_SNAP}\n"
    )
    common = (
        "You are a coding agent answering a planning-time evaluation question.\n"
        "Use only the provided snapshots, tools, and MCP servers for this run.\n"
        "Do not read Ground Truth, evaluation packages, score files, or files "
        "outside the allowed snapshots and tool outputs.\n"
        f"Question: {query}\n"
        "Return JSON only with keys: answer, impacted_files, dependencies, "
        "citations, unknown, breaking_change.\n"
        "impacted_files is a list of repo-relative paths that would need "
        "modification.\n"
        "dependencies is a list of objects with source, target, and kind.\n"
        "citations is a list of objects with path, line, and quote from source.\n"
        "unknown is a list of unresolved facts.\n"
        "breaking_change is true, false, or null when not an API-contract question.\n"
    )
    if warm:
        common += "This is a warm-start run. The snapshots are already local.\n"
    if api_pair:
        common += (
            "API contract files:\n"
            f"- baseline: {api_pair['baseline_path']}\n"
            f"- candidate: {api_pair['candidate_path']}\n"
        )
        if spec["oasdiff"]:
            common += (
                "Local oasdiff copies in the working directory:\n"
                "- ./baseline.yaml\n"
                "- ./candidate.yaml\n"
            )
    if config_id == "N1":
        prompt = (
            common
            + "Allowed tools: Read, Grep, Glob only. Do not use Graphify, MCP, "
            "Bash, oasdiff, or graphify-out.\n"
            + sources
        )
    elif config_id in {"N2", "N3"}:
        prompt = common + sources
        if spec["graphify"]:
            prompt += (
                "Graphify CLI is available. Reuse existing snapshot graphs. "
                "Do not extract, update, or rebuild any graph.\n"
                f"Graphify binary: {GRAPHIFY}\n"
                f"ShopNova graph: {SN_GRAPH}\n"
                f"ERPNext graph: {ERP_GRAPH}\n"
                f"Frappe graph: {FR_GRAPH}\n"
            )
        if spec["oasdiff"]:
            prompt += (
                "oasdiff is available on PATH for OpenAPI diffs. Use "
                "`oasdiff breaking <baseline> <candidate>` when comparing specs.\n"
            )
        if spec["jira_mcp"]:
            prompt += (
                "Official Atlassian Cloud Jira/Confluence MCP tools may be used "
                "when they help. Use only the authorized ShopNova Jira Cloud "
                "project. Do not use corporate Jira Data Center hosts.\n"
            )
    elif config_id in {"N4", "N6"}:
        prompt = (
            common
            + "Kernector MCP tools listed by the connected server may be used "
            "when they help. Do not substitute local files, RAG indexes, or "
            "other MCP servers for Kernector.\n"
            + sources
        )
    else:
        prompt = common + sources
        if spec["oasdiff"]:
            prompt += (
                "oasdiff is available for OpenAPI diffs. Use "
                "`oasdiff breaking <baseline> <candidate>` when comparing specs.\n"
            )
        if spec["jira_mcp"]:
            prompt += (
                "Official Atlassian Cloud Jira/Confluence MCP tools may be used "
                "when they help. Use only the authorized ShopNova Jira Cloud "
                "project. Do not use corporate Jira Data Center hosts.\n"
            )
    lowered = prompt.lower()
    for marker in LEAK_MARKERS:
        if marker in lowered:
            raise ValueError(f"prompt leaked Ground Truth marker: {marker}")
    return prompt


def subset_code_cases() -> list[dict[str, Any]]:
    """Return the predetermined code-impact subset.

    Returns:
        list[dict[str, Any]]: Case rows.
    """
    by_id = {str(row["case_id"]): row for row in load_cases()}
    missing = [case_id for case_id in PREDECLARED_CODE_CASES if case_id not in by_id]
    if missing:
        raise SystemExit(f"missing subset cases: {missing}")
    return [by_id[case_id] for case_id in PREDECLARED_CODE_CASES]


def api_pair_rows() -> list[dict[str, Any]]:
    """Return predetermined OpenAPI pairs with snapshot paths.

    Returns:
        list[dict[str, Any]]: Pair rows without Ground Truth labels.
    """
    manifest = json.loads(API_MANIFEST.read_text(encoding="utf-8"))
    by_id = {str(row["pair_id"]): row for row in manifest.get("pairs") or []}
    rows = []
    for pair_id in PREDECLARED_API_PAIRS:
        row = dict(by_id[pair_id])
        row["baseline_path"] = str(OPENAPI_ROOT / row["baseline_spec"])
        row["candidate_path"] = str(OPENAPI_ROOT / row["candidate_spec"])
        row["query"] = (
            "Compare the baseline and candidate OpenAPI specifications. "
            "Report whether the candidate introduces a breaking API change "
            "and cite the contract evidence."
        )
        rows.append(row)
    return rows


def parse_cursor_stream(path: Path) -> dict[str, Any]:
    """Parse Cursor stream-json into traces and the final result.

    Args:
        path (Path): stream-json output.

    Returns:
        dict[str, Any]: Parsed session.
    """
    tools: list[dict[str, Any]] = []
    pending: dict[str, dict[str, Any]] = {}
    result: dict[str, Any] = {}
    model = "NOT_MEASURABLE"
    turns = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            model = str(event.get("model") or model)
        if event.get("type") == "assistant":
            turns += 1
        if event.get("type") == "tool_call" and event.get("subtype") == "started":
            payload = event.get("tool_call") or {}
            name = None
            inp: Any = None
            if isinstance(payload.get("mcpToolCall"), Mapping):
                mcp = payload["mcpToolCall"]
                args = mcp.get("args") or {}
                provider = str(
                    args.get("providerIdentifier")
                    or mcp.get("providerIdentifier")
                    or ""
                )
                tool = str(
                    args.get("name") or mcp.get("toolName") or args.get("toolName") or ""
                )
                name = f"{provider}-{tool}" if provider and tool else (tool or provider)
                inp = args.get("args")
            elif isinstance(payload.get("getMcpToolsToolCall"), Mapping):
                args = payload["getMcpToolsToolCall"].get("args") or {}
                name = f"getMcpTools:{args.get('server')}/{args.get('toolName')}"
                inp = args
            else:
                keys = [key for key in payload if key.endswith("ToolCall")]
                name = keys[0] if keys else "tool_call"
                inner = payload.get(name) if keys else payload
                inp = inner.get("args") if isinstance(inner, Mapping) else inner
            row = {
                "id": event.get("call_id") or event.get("toolCallId"),
                "name": name,
                "input": inp,
                "denied": False,
                "result_preview": "",
            }
            tools.append(row)
            if row.get("id"):
                pending[str(row["id"])] = row
        if event.get("type") == "tool_call" and event.get("subtype") == "completed":
            tool_id = str(event.get("call_id") or event.get("toolCallId") or "")
            row = pending.get(tool_id)
            blob = json.dumps(event.get("tool_call") or {}, default=str)
            denied = "rejected" in blob.lower() or "denied" in blob.lower()
            if row is not None:
                row["denied"] = denied
                row["result_preview"] = blob[:500]
        if event.get("type") == "result":
            result = event
    usage = result.get("usage") or {}
    normalized = {
        "duration_ms": result.get("duration_ms"),
        "num_turns": turns or None,
        "is_error": result.get("is_error"),
        "total_cost_usd": None,
        "result": result.get("result"),
        "usage": {
            "input_tokens": usage.get("inputTokens") or usage.get("input_tokens"),
            "output_tokens": usage.get("outputTokens") or usage.get("output_tokens"),
            "cache_read_input_tokens": usage.get("cacheReadTokens")
            or usage.get("cache_read_input_tokens"),
            "cache_creation_input_tokens": usage.get("cacheWriteTokens")
            or usage.get("cache_creation_input_tokens"),
        },
        "model": model,
    }
    return {"tools": tools, "result": normalized, "model": model}


def _mcp_invoked(tools: list[Mapping[str, Any]], config_id: str) -> bool:
    """Return whether the declared MCP was genuinely invoked.

    Args:
        tools (list[Mapping[str, Any]]): Tool calls.
        config_id (str): Native configuration id.

    Returns:
        bool: True when a matching MCP tool ran without denial.
    """
    spec = CONFIGS[config_id]
    if not spec["jira_mcp"] and not spec["kernector_mcp"]:
        return True
    for tool in tools:
        if tool.get("denied"):
            continue
        name = str(tool.get("name") or "").lower()
        if spec["jira_mcp"] and (
            name.startswith("mcp__atlassian__")
            or name.startswith("atlassian-")
            or name.startswith("getmcptools:atlassian")
        ) and not name.startswith("jira"):
            return True
        if spec["kernector_mcp"] and (
            name.startswith("mcp__kernector__")
            or name.startswith("kernector-")
            or name.startswith("getmcptools:kernector")
        ):
            return True
    return False


def _cursor_dc_leak(tools: list[Mapping[str, Any]], stream_text: str = "") -> bool:
    """Return whether a Cursor session used corporate Jira Data Center MCP.

    Args:
        tools (list[Mapping[str, Any]]): Parsed tool calls.
        stream_text (str): Optional raw stream text.

    Returns:
        bool: True when DC MCP tools or the corporate host appear.
    """
    haystacks = [stream_text.lower()]
    for tool in tools:
        name = str(tool.get("name") or "").lower()
        preview = str(tool.get("result_preview") or "").lower()
        inp = json.dumps(tool.get("input") or {}, default=str).lower()
        haystacks.extend((name, preview, inp))
        if (
            name.startswith("jira-")
            or name.startswith("mcp__jira__")
            or name.startswith("getmcptools:jira")
        ):
            return True
    blob = "\n".join(haystacks)
    # The authorized prompt forbids corporate Data Center hosts, so the
    # prohibition sentence itself is not evidence of a DC MCP invocation.
    inspected = blob.replace(
        "do not use corporate jira data center hosts.",
        "",
    )
    return CORPORATE_JIRA_HOST in inspected or "jira data center" in inspected


def _cursor_isolation_blockers(config_id: str, listing: str) -> list[str]:
    """Return fail-closed MCP listing blockers for one Cursor configuration.

    Args:
        config_id (str): N5 or N6.
        listing (str): Isolated `agent mcp list` text.

    Returns:
        list[str]: Blocker messages.
    """
    spec = CONFIGS[config_id]
    blockers: list[str] = []
    if _jira_dc_enabled(listing):
        blockers.append(
            "Cursor Jira DC MCP is configured against a corporate host outside "
            "the approved ShopNova/OpenAPI corpus; native Cursor execution is "
            "fail-closed for unauthorized private-data processing"
        )
    if spec["jira_mcp"] and not _atlassian_connected(listing):
        blockers.append(
            "Cursor official Atlassian Cloud MCP is not authenticated in the "
            "isolated evaluation workspace"
        )
    if spec["kernector_mcp"] and not _line_ready(listing, "kernector"):
        blockers.append(
            "Kernector MCP is not ready in the isolated Cursor evaluation workspace"
        )
    return blockers


def _session_from_claude(
    config_id: str,
    case_id: str,
    query: str,
    *,
    stream_path: Path,
    err_path: Path,
    proc: subprocess.CompletedProcess[str] | None,
    elapsed_ms: float | None,
    start_mode: str,
) -> dict[str, Any]:
    """Build a session record from Claude stream-json output.

    Args:
        config_id (str): Native configuration id.
        case_id (str): Case or pair id.
        query (str): Prompt question.
        stream_path (Path): stream-json path.
        err_path (Path): stderr path.
        proc (subprocess.CompletedProcess[str] | None): Process result.
        elapsed_ms (float | None): Measured latency.
        start_mode (str): cold or warm.

    Returns:
        dict[str, Any]: Session evidence.
    """
    parsed = (
        parse_stream(stream_path) if stream_path.is_file() else {"tools": [], "result": {}}
    )
    result = parsed.get("result") or {}
    usage = result.get("usage") or {}
    tools = parsed.get("tools") or []
    return {
        "case_id": case_id,
        "config_id": config_id,
        "query": query,
        "native_execution": True,
        "agent": CONFIGS[config_id]["agent"],
        "start_mode": start_mode,
        "exit_code": None if proc is None else proc.returncode,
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
        "tools": tools,
        "tool_call_count": len(tools),
        "graphify_used": graphify_used(tools),
        "mcp_invoked": _mcp_invoked(tools, config_id),
        "answer_text": str(result.get("result") or ""),
        "stderr_preview": err_path.read_text(encoding="utf-8")[:500]
        if err_path.is_file()
        else "",
    }


def run_claude_session(
    config_id: str,
    case_id: str,
    query: str,
    *,
    api_pair: Mapping[str, Any] | None = None,
    start_mode: str = "cold",
    reuse: bool = True,
) -> dict[str, Any]:
    """Run one genuine Claude Code session with a clean conversation.

    Args:
        config_id (str): N1-N4.
        case_id (str): Case or pair id.
        query (str): Evaluation question.
        api_pair (Mapping[str, Any] | None): Optional API pair.
        start_mode (str): cold or warm.
        reuse (bool): Reuse an existing complete stream.

    Returns:
        dict[str, Any]: Session evidence.
    """
    spec = CONFIGS[config_id]
    work = Path(f"/tmp/t193u_{config_id.lower()}") / start_mode / case_id
    work.mkdir(parents=True, exist_ok=True)
    stream_path = work / "stream.jsonl"
    err_path = work / "stderr.txt"
    prompt_path = work / "prompt.txt"
    prompt = agent_prompt(config_id, query, api_pair=api_pair, warm=start_mode == "warm")
    prompt_path.write_text(prompt, encoding="utf-8")
    if api_pair:
        shutil.copyfile(str(api_pair["baseline_path"]), work / "baseline.yaml")
        shutil.copyfile(str(api_pair["candidate_path"]), work / "candidate.yaml")
    if reuse and stream_path.is_file() and stream_path.stat().st_size > 0:
        session = _session_from_claude(
            config_id,
            case_id,
            query,
            stream_path=stream_path,
            err_path=err_path,
            proc=None,
            elapsed_ms=None,
            start_mode=start_mode,
        )
        if session.get("answer_text") and not session.get("is_error"):
            session["reused_stream"] = True
            return session
    tools = ",".join(spec["tools"])
    allowed = list(spec["tools"])
    mcp_configs = write_claude_mcp_configs()
    permission_mode = str(spec["permission_mode"])
    mcp_config: Path | None = None
    if spec["jira_mcp"]:
        allowed.append("mcp__atlassian__*")
        mcp_config = mcp_configs["atlassian"]
        if permission_mode == "dontAsk":
            permission_mode = "auto"
    if spec["kernector_mcp"]:
        allowed.append("mcp__kernector__*")
        mcp_config = mcp_configs["kernector"]
        permission_mode = "auto"
    cmd = [
        "claude",
        "-p",
        prompt,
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
        ",".join(allowed),
        "--strict-mcp-config",
        "--add-dir",
        str(SN_SNAP),
        "--add-dir",
        str(ERP_SNAP),
        "--add-dir",
        str(FR_SNAP),
        "--max-turns",
        str(MAX_TURNS),
        "--no-session-persistence",
    ]
    if mcp_config is not None:
        cmd.extend(["--mcp-config", str(mcp_config)])
    if spec["graphify"]:
        cmd.extend(
            [
                "--add-dir",
                str(SN_GRAPH.parent),
                "--add-dir",
                str(ERP_GRAPH.parent),
                "--add-dir",
                str(FR_GRAPH.parent),
            ]
        )
    if api_pair:
        cmd.extend(["--add-dir", str(OPENAPI_ROOT / "specs")])
    if spec["oasdiff"]:
        _write_oasdiff_wrapper(work)
    env = os.environ.copy()
    env["PATH"] = (
        str(work)
        + os.pathsep
        + str(REPO / ".venv" / "bin")
        + os.pathsep
        + env.get("PATH", "")
    )
    started = time.perf_counter()
    try:
        with stream_path.open("w", encoding="utf-8") as stdout, err_path.open(
            "w", encoding="utf-8"
        ) as stderr:
            proc = subprocess.run(
                cmd,
                cwd=str(work),
                stdout=stdout,
                stderr=stderr,
                text=True,
                timeout=TIMEOUT_S,
                check=False,
                env=env,
            )
    except subprocess.TimeoutExpired:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        return {
            "case_id": case_id,
            "config_id": config_id,
            "query": query,
            "native_execution": True,
            "agent": "Claude Code",
            "start_mode": start_mode,
            "error": "timeout",
            "elapsed_ms": elapsed_ms,
            "answer_text": "",
            "tools": [],
        }
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    dest = RUN_DIR / "traces" / config_id / start_mode / case_id
    dest.mkdir(parents=True, exist_ok=True)
    _write_redacted_text(dest / "stream.jsonl", stream_path.read_text(encoding="utf-8"))
    if err_path.is_file():
        _write_redacted_text(dest / "stderr.txt", err_path.read_text(encoding="utf-8"))
    _write_redacted_text(dest / "prompt.txt", prompt_path.read_text(encoding="utf-8"))
    session = _session_from_claude(
        config_id,
        case_id,
        query,
        stream_path=stream_path,
        err_path=err_path,
        proc=proc,
        elapsed_ms=elapsed_ms,
        start_mode=start_mode,
    )
    session["permission_mode"] = permission_mode
    session["mcp_config"] = None if mcp_config is None else mcp_config.name
    return session


def run_cursor_session(
    config_id: str,
    case_id: str,
    query: str,
    *,
    api_pair: Mapping[str, Any] | None = None,
    start_mode: str = "cold",
    reuse: bool = False,
) -> dict[str, Any]:
    """Run one genuine Cursor Agent session with a clean conversation.

    Args:
        config_id (str): N5 or N6.
        case_id (str): Case or pair id.
        query (str): Evaluation question.
        api_pair (Mapping[str, Any] | None): Optional API pair.
        start_mode (str): cold or warm.
        reuse (bool): Reuse an existing complete stream.

    Returns:
        dict[str, Any]: Session evidence.
    """
    work = CURSOR_WORK_ROOT / config_id.lower() / start_mode / case_id
    work.mkdir(parents=True, exist_ok=True)
    stream_path = work / "stream.jsonl"
    err_path = work / "stderr.txt"
    prompt_path = work / "prompt.txt"
    prompt = agent_prompt(config_id, query, api_pair=api_pair, warm=start_mode == "warm")
    prompt_path.write_text(prompt, encoding="utf-8")
    if api_pair:
        shutil.copyfile(str(api_pair["baseline_path"]), work / "baseline.yaml")
        shutil.copyfile(str(api_pair["candidate_path"]), work / "candidate.yaml")
    agent = _which("agent") or _which("cursor-agent") or "agent"
    listing = _mcp_list(agent, cwd=work)
    isolation_blockers = _cursor_isolation_blockers(config_id, listing)
    if isolation_blockers:
        return {
            "case_id": case_id,
            "config_id": config_id,
            "query": query,
            "native_execution": False,
            "agent": "Cursor",
            "start_mode": start_mode,
            "error": "mcp_isolation_failed",
            "isolation_blockers": isolation_blockers,
            "cursor_mcp_list": listing,
            "dc_mcp_leak": _jira_dc_enabled(listing),
            "answer_text": "",
            "tools": [],
            "mcp_invoked": False,
        }
    if reuse and stream_path.is_file() and stream_path.stat().st_size > 0:
        parsed = parse_cursor_stream(stream_path)
        result = parsed.get("result") or {}
        tools = parsed.get("tools") or []
        stream_text = stream_path.read_text(encoding="utf-8")
        if (
            result.get("result")
            and not result.get("is_error")
            and not _cursor_dc_leak(tools, stream_text)
        ):
            dest = RUN_DIR / "traces" / config_id / start_mode / case_id
            dest.mkdir(parents=True, exist_ok=True)
            _write_redacted_text(dest / "stream.jsonl", stream_text)
            if err_path.is_file():
                _write_redacted_text(
                    dest / "stderr.txt", err_path.read_text(encoding="utf-8")
                )
            if prompt_path.is_file():
                _write_redacted_text(
                    dest / "prompt.txt", prompt_path.read_text(encoding="utf-8")
                )
            return {
                "case_id": case_id,
                "config_id": config_id,
                "query": query,
                "native_execution": True,
                "agent": "Cursor",
                "start_mode": start_mode,
                "reused_stream": True,
                "elapsed_ms": result.get("duration_ms"),
                "duration_ms": result.get("duration_ms"),
                "num_turns": result.get("num_turns"),
                "is_error": result.get("is_error"),
                "total_cost_usd": None,
                "usage": result.get("usage") or {},
                "model": parsed.get("model"),
                "answer_text": str(result.get("result") or ""),
                "tools": tools,
                "tool_call_count": len(tools),
                "graphify_used": False,
                "mcp_invoked": _mcp_invoked(tools, config_id),
                "dc_mcp_leak": False,
                "cursor_mcp_list": listing,
                "error": None,
            }
    if CONFIGS[config_id]["oasdiff"]:
        _write_oasdiff_wrapper(work)
    cmd = [
        agent,
        "-p",
        prompt,
        "--print",
        "--output-format",
        "stream-json",
        "--approve-mcps",
        "--trust",
        "--force",
        "--mode",
        "ask",
        "--model",
        CURSOR_MODEL,
        "--workspace",
        str(work),
        "--add-dir",
        str(SN_SNAP),
        "--add-dir",
        str(ERP_SNAP),
        "--add-dir",
        str(FR_SNAP),
    ]
    if api_pair:
        cmd.extend(["--add-dir", str(OPENAPI_ROOT / "specs")])
    env = os.environ.copy()
    env["PATH"] = (
        str(work)
        + os.pathsep
        + str(REPO / ".venv" / "bin")
        + os.pathsep
        + env.get("PATH", "")
    )
    started = time.perf_counter()
    try:
        with stream_path.open("w", encoding="utf-8") as stdout, err_path.open(
            "w", encoding="utf-8"
        ) as stderr:
            proc = subprocess.run(
                cmd,
                cwd=str(work),
                stdout=stdout,
                stderr=stderr,
                text=True,
                timeout=TIMEOUT_S,
                check=False,
                env=env,
            )
    except subprocess.TimeoutExpired:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        return {
            "case_id": case_id,
            "config_id": config_id,
            "query": query,
            "native_execution": True,
            "agent": "Cursor",
            "start_mode": start_mode,
            "error": "timeout",
            "elapsed_ms": elapsed_ms,
            "answer_text": "",
            "tools": [],
        }
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    dest = RUN_DIR / "traces" / config_id / start_mode / case_id
    dest.mkdir(parents=True, exist_ok=True)
    if stream_path.is_file():
        _write_redacted_text(dest / "stream.jsonl", stream_path.read_text(encoding="utf-8"))
    if err_path.is_file():
        _write_redacted_text(dest / "stderr.txt", err_path.read_text(encoding="utf-8"))
    _write_redacted_text(dest / "prompt.txt", prompt_path.read_text(encoding="utf-8"))
    parsed = (
        parse_cursor_stream(stream_path) if stream_path.is_file() else {"tools": [], "result": {}}
    )
    result = parsed.get("result") or {}
    tools = parsed.get("tools") or []
    stream_text = stream_path.read_text(encoding="utf-8") if stream_path.is_file() else ""
    dc_leak = _cursor_dc_leak(tools, stream_text)
    return {
        "case_id": case_id,
        "config_id": config_id,
        "query": query,
        "native_execution": True,
        "agent": "Cursor",
        "start_mode": start_mode,
        "exit_code": proc.returncode,
        "elapsed_ms": elapsed_ms,
        "duration_ms": result.get("duration_ms"),
        "num_turns": result.get("num_turns"),
        "is_error": result.get("is_error") or dc_leak,
        "total_cost_usd": None,
        "usage": result.get("usage") or {},
        "tools": tools,
        "tool_call_count": len(tools),
        "graphify_used": False,
        "mcp_invoked": (not dc_leak) and _mcp_invoked(tools, config_id),
        "dc_mcp_leak": dc_leak,
        "cursor_mcp_list": listing,
        "model": parsed.get("model") or CURSOR_MODEL,
        "answer_text": "" if dc_leak else str(result.get("result") or ""),
        "error": "dc_mcp_leak" if dc_leak else None,
        "stderr_preview": err_path.read_text(encoding="utf-8")[:500]
        if err_path.is_file()
        else "",
    }


@contextmanager
def isolate_cursor_mcp(config_id: str) -> Iterator[None]:
    """Enable only the MCP servers declared for a Cursor configuration.

    Args:
        config_id (str): N5 or N6.

    Yields:
        None: Isolation window.
    """
    agent = _which("agent") or _which("cursor-agent")
    if not agent or CONFIGS[config_id]["agent"] != "Cursor":
        yield
        return
    spec = CONFIGS[config_id]
    _run([agent, "mcp", "disable", "jira"], timeout=40, cwd=REPO)
    if spec["jira_mcp"]:
        _run([agent, "mcp", "enable", "atlassian"], timeout=40, cwd=REPO)
        _run([agent, "mcp", "disable", "kernector"], timeout=40, cwd=REPO)
    if spec["kernector_mcp"]:
        _run([agent, "mcp", "enable", "kernector"], timeout=40, cwd=REPO)
        _run([agent, "mcp", "disable", "atlassian"], timeout=40, cwd=REPO)
    try:
        yield
    finally:
        _run([agent, "mcp", "enable", "atlassian"], timeout=40, cwd=REPO)
        _run([agent, "mcp", "enable", "kernector"], timeout=40, cwd=REPO)
        _run([agent, "mcp", "disable", "jira"], timeout=40, cwd=REPO)


def preserve_historical_sessions(config_ids: list[str]) -> None:
    """Copy existing N2/N3 session artifacts before a rerun.

    Args:
        config_ids (list[str]): Configurations about to execute.
    """
    hist = RUN_DIR / HISTORICAL_DIR_NAME
    hist.mkdir(parents=True, exist_ok=True)
    for config_id in config_ids:
        if config_id not in {"N2", "N3"}:
            continue
        src = RUN_DIR / f"{config_id.lower()}_sessions.json"
        dest = hist / src.name
        if src.is_file() and not dest.is_file():
            shutil.copyfile(src, dest)
        scores = RUN_DIR / f"{config_id.lower()}_scores.json"
        if scores.is_file() and not (hist / scores.name).is_file():
            shutil.copyfile(scores, hist / scores.name)
        api_scores = RUN_DIR / f"{config_id.lower()}_api_scores.json"
        if api_scores.is_file() and not (hist / api_scores.name).is_file():
            shutil.copyfile(api_scores, hist / api_scores.name)


def preserve_unauthorized_n5() -> None:
    """Copy unauthorized N5 Data Center MCP artifacts before a Cloud rerun."""
    hist = RUN_DIR / UNAUTHORIZED_N5_DIR_NAME
    hist.mkdir(parents=True, exist_ok=True)
    marker = hist / "PROVENANCE.txt"
    if not marker.is_file():
        marker.write_text(
            "Unauthorized N5 traces: isolated /tmp workspace loaded corporate "
            "Jira Data Center MCP. Not authorized Jira Cloud evidence.\n",
            encoding="utf-8",
        )
    src = RUN_DIR / "n5_sessions.json"
    if src.is_file() and not (hist / src.name).is_file():
        shutil.copyfile(src, hist / src.name)
    traces = RUN_DIR / "traces" / "N5"
    dest_traces = hist / "traces_N5"
    if traces.is_dir() and not dest_traces.exists():
        shutil.copytree(traces, dest_traces)
    tmp = Path("/tmp/t193u_n5")
    dest_tmp = hist / "tmp_t193u_n5"
    if tmp.is_dir() and not dest_tmp.exists():
        shutil.copytree(tmp, dest_tmp)


def _write_redacted_text(path: Path, text: str) -> None:
    """Write a trace file with workstation paths redacted.

    Args:
        path (Path): Destination.
        text (str): Raw trace text.
    """
    path.write_text(str(redact(text)), encoding="utf-8")


def blocked_payload(config_id: str, blockers: list[str]) -> dict[str, Any]:
    """Return a fail-closed configuration result.

    Args:
        config_id (str): Native configuration id.
        blockers (list[str]): Exact blockers.

    Returns:
        dict[str, Any]: Blocked payload.
    """
    return {
        "config_id": config_id,
        "name": CONFIGS[config_id]["name"],
        "status": "BLOCKED",
        "native_execution": False,
        "blockers": blockers,
        "cases": [],
        "metrics": {
            "retrieval_precision": "NOT_MEASURABLE",
            "retrieval_recall": "NOT_MEASURABLE",
            "retrieval_f1": "NOT_MEASURABLE",
            "impact_precision": "NOT_MEASURABLE",
            "impact_recall": "NOT_MEASURABLE",
            "impact_f1": "NOT_MEASURABLE",
        },
    }


def score_api_sessions(sessions: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Score API sessions against single-author Ground Truth after execution.

    Args:
        sessions (list[Mapping[str, Any]]): API session rows.

    Returns:
        dict[str, Any]: Diagnostic API scores.
    """
    gt = {
        str(row["pair_id"]): row
        for row in json.loads(API_GT.read_text(encoding="utf-8")).get("pairs") or []
    }
    rows = []
    correct = 0
    measured = 0
    for session in sessions:
        pair_id = str(session.get("case_id"))
        gold = gt.get(pair_id) or {}
        expected = gold.get("expected_breaking")
        predicted = None
        text = str(session.get("answer_text") or "")
        try:
            start = text.find("{")
            end = text.rfind("}")
            if start >= 0 and end > start:
                payload = json.loads(text[start : end + 1])
                if isinstance(payload.get("breaking_change"), bool):
                    predicted = payload["breaking_change"]
        except json.JSONDecodeError:
            predicted = None
        if predicted is None:
            lowered = text.lower()
            if "breaking" in lowered and "non-breaking" not in lowered:
                predicted = True
            elif "non-breaking" in lowered or "not breaking" in lowered:
                predicted = False
        match = predicted is not None and predicted == expected
        if predicted is not None:
            measured += 1
            if match:
                correct += 1
        rows.append(
            {
                "pair_id": pair_id,
                "predicted_breaking": predicted,
                "expected_breaking": expected,
                "match": match,
                "status": "EXPLORATORY" if predicted is not None else "INCONCLUSIVE",
            }
        )
    accuracy = (correct / measured) if measured else "NOT_MEASURABLE"
    return {
        "acceptance_grade": False,
        "dual_reviewed": False,
        "measured_pairs": measured,
        "correct_pairs": correct,
        "accuracy": accuracy,
        "pairs": rows,
        "note": "API Ground Truth is single-author and not acceptance-grade.",
    }


def run_config(config_id: str, probe: Mapping[str, Any]) -> dict[str, Any]:
    """Execute one native configuration or record fail-closed blockers.

    Args:
        config_id (str): N1-N6.
        probe (Mapping[str, Any]): Capability probe.

    Returns:
        dict[str, Any]: Configuration result.
    """
    blockers = config_blockers(config_id, probe)
    spec = CONFIGS[config_id]
    incomplete = bool(blockers)
    if incomplete:
        payload = blocked_payload(config_id, blockers)
        dump_json(RUN_DIR / f"{config_id.lower()}_sessions.json", payload)
        return payload

    runner = run_claude_session if spec["agent"] == "Claude Code" else run_cursor_session
    reuse = config_id in {"N1", "N5", "N6"}
    sessions: list[dict[str, Any]] = []
    api_sessions: list[dict[str, Any]] = []
    rate_limited = False
    for case in subset_code_cases():
        if rate_limited:
            sessions.append(
                {
                    "case_id": case["case_id"],
                    "config_id": config_id,
                    "error": "skipped_after_rate_limit",
                    "answer_text": "",
                }
            )
            continue
        session = runner(
            config_id, str(case["case_id"]), str(case["query"]), reuse=reuse
        )
        sessions.append(session)
        if is_rate_limited(session):
            rate_limited = True
    if not rate_limited:
        warm = runner(
            config_id,
            "PROS-001",
            str(subset_code_cases()[0]["query"]),
            start_mode="warm",
            reuse=reuse,
        )
        dump_json(RUN_DIR / f"{config_id.lower()}_warm_start.json", warm)
        if not is_rate_limited(warm):
            repeat = runner(
                config_id,
                "PROS-001",
                str(subset_code_cases()[0]["query"]),
                start_mode="repeat",
                reuse=reuse,
            )
            dump_json(RUN_DIR / f"{config_id.lower()}_repeat.json", repeat)
            if is_rate_limited(repeat):
                rate_limited = True
    if not rate_limited:
        for pair in api_pair_rows():
            session = runner(
                config_id,
                str(pair["pair_id"]),
                str(pair["query"]),
                api_pair=pair,
                reuse=reuse,
            )
            api_sessions.append(session)
            if is_rate_limited(session):
                rate_limited = True
                break

    measured_model = MODEL if spec["agent"] == "Claude Code" else CURSOR_MODEL
    observed = sessions + api_sessions
    invoked_rows = [row for row in observed if row.get("mcp_invoked")]
    skipped_mcp = [
        str(row.get("case_id") or row.get("pair_id") or "")
        for row in observed
        if not row.get("mcp_invoked")
    ]
    if spec["jira_mcp"] or spec["kernector_mcp"]:
        mcp_ok = bool(invoked_rows)
    else:
        mcp_ok = True
    dc_leak = any(row.get("dc_mcp_leak") for row in observed)
    isolation_failed = any(row.get("error") == "mcp_isolation_failed" for row in observed)
    code_payload = {
        "config_id": config_id,
        "name": spec["name"],
        "cases": sessions,
        "native_execution": True,
        "agent": spec["agent"],
        "model": measured_model,
    }
    scores = score_sessions(config_id, code_payload) if sessions else {}
    api_scores = score_api_sessions(api_sessions) if api_sessions else {}
    status = (
        "INCOMPLETE"
        if rate_limited or not mcp_ok or dc_leak or isolation_failed
        else "EXPLORATORY"
    )
    extra_blockers = list(blockers)
    if rate_limited:
        extra_blockers.append("Native agent usage limit interrupted remaining sessions")
    if dc_leak:
        extra_blockers.append(
            "Unauthorized Jira Data Center MCP appeared in a Cursor session"
        )
    if isolation_failed:
        extra_blockers.append(
            "Isolated Cursor MCP listing failed closed before native execution"
        )
    if not mcp_ok:
        extra_blockers.append("Declared MCP tools were not observed in any native session")
    elif skipped_mcp:
        extra_blockers.append(
            "Declared MCP was available but unused in: " + ", ".join(skipped_mcp)
        )
    payload = {
        "config_id": config_id,
        "name": spec["name"],
        "status": status,
        "native_execution": True,
        "incomplete_declared_integrations": (not mcp_ok)
        or rate_limited
        or dc_leak
        or isolation_failed,
        "blockers": extra_blockers,
        "model": measured_model,
        "claude_version": (probe.get("claude") or {}).get("version"),
        "cursor_version": (probe.get("cursor") or {}).get("version"),
        "mcp_invoked": mcp_ok,
        "sessions_without_mcp": skipped_mcp,
        "cases": sessions,
        "api_sessions": api_sessions,
        "scores": scores,
        "api_scores": api_scores,
        "rate_limited": rate_limited,
        "acceptance_grade": False,
        "comparison_class": "different_model_vs_frozen_deepseek_overlays",
        "missing_evidence": [
            "Confluence unavailable on authorized Jira Cloud site",
            "ShopNova Jira Cloud links and attachments are absent from live issues",
            "39 leftover corpus Tests remain uncreated",
        ],
    }
    dump_json(RUN_DIR / f"{config_id.lower()}_sessions.json", payload)
    if scores:
        dump_json(RUN_DIR / f"{config_id.lower()}_scores.json", scores)
    if api_scores:
        dump_json(RUN_DIR / f"{config_id.lower()}_api_scores.json", api_scores)
    return payload


def summarize(results: Mapping[str, Mapping[str, Any]], probe: Mapping[str, Any]) -> dict[str, Any]:
    """Build the t193u execution summary.

    Args:
        results (Mapping[str, Mapping[str, Any]]): Per-config results.
        probe (Mapping[str, Any]): Capability probe.

    Returns:
        dict[str, Any]: Summary payload.
    """
    executed = [
        config_id
        for config_id, row in results.items()
        if row.get("native_execution")
    ]
    blocked = [
        config_id for config_id, row in results.items() if row.get("status") == "BLOCKED"
    ]
    return {
        "run_id": "t193u",
        "generated_at": utc_now(),
        "canonical_dashboard_preserved": True,
        "canonical_dashboard": str(CANONICAL.relative_to(REPO)),
        "executed_native_configs": executed,
        "blocked_configs": blocked,
        "incomplete_configs": [
            config_id
            for config_id, row in results.items()
            if row.get("status") == "INCOMPLETE"
        ],
        "acceptance_status": "INCONCLUSIVE",
        "differentiation": "INCONCLUSIVE",
        "reason": (
            "Acceptance Ground Truth is unapproved. Executed scores are "
            "exploratory diagnostics only."
        ),
        "results": {
            config_id: {
                "status": row.get("status"),
                "native_execution": row.get("native_execution"),
                "blockers": row.get("blockers") or [],
            }
            for config_id, row in results.items()
        },
        "probe_blockers": probe.get("blockers"),
    }


def main(argv: list[str] | None = None) -> int:
    """Run probe, declaration, native sessions, and scoring.

    Args:
        argv (list[str] | None): CLI arguments.

    Returns:
        int: Process exit code.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stage",
        choices=("probe", "declare", "run", "all"),
        default="all",
    )
    parser.add_argument(
        "--config",
        choices=tuple(CONFIGS),
        action="append",
        help="Limit execution to one or more native configurations.",
    )
    args = parser.parse_args(argv)
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    probe = probe_capabilities()
    dump_json(RUN_DIR / "capability_probe.json", probe)
    if args.stage == "probe":
        return 0
    write_subset_declaration()
    if args.stage == "declare":
        return 0
    selected = list(args.config) if args.config else [
        config_id for config_id in CONFIGS if config_id != "N1"
    ]
    if "N1" in selected:
        selected = [item for item in selected if item != "N1"]
    preserve_historical_sessions(selected)
    if "N5" in selected:
        preserve_unauthorized_n5()
    results: dict[str, dict[str, Any]] = {}
    for config_id in CONFIGS:
        existing = RUN_DIR / f"{config_id.lower()}_sessions.json"
        if config_id not in selected and existing.is_file():
            payload = json.loads(existing.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                results[config_id] = payload
    for config_id in selected:
        with isolate_cursor_mcp(config_id):
            results[config_id] = run_config(config_id, probe)
    summary = summarize(results, probe)
    dump_json(RUN_DIR / "execution_summary.json", summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
