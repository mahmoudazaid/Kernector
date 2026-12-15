#!/usr/bin/env python3
"""Capture live MCP tools/list + tools/call into a sanitized package (#649).

Provider- and IDE-agnostic. Uses an already-authorized MCP server process
(stdio JSON-RPC). Kernector does not store tracker credentials — the MCP
server you launch must already be authenticated via its own config/env.

Examples:
  # 1) Capture tools/list only (still not enough for live create verification)
  KERNECTOR_649_MCP_COMMAND='npx -y @some/jira-mcp' \\
    uv run python docs/spikes/649-external-mcp-execution/poc/capture_live_mcp.py \\
      --tool-key jira_cloud_mcp --list-only --out /tmp/tools_list.json

  # 2) Full live capture: metadata discover + approved create + follow-up read
  KERNECTOR_649_MCP_COMMAND='npx -y @some/jira-mcp' \\
  KERNECTOR_649_LIVE_PROJECT_REF=KERNECTORPROBE \\
    uv run python docs/spikes/649-external-mcp-execution/poc/capture_live_mcp.py \\
      --tool-key jira_cloud_mcp \\
      --create-tool createJiraIssue \\
      --create-args '{"projectKey":"KERNECTORPROBE","summary":"649 live probe","issueTypeName":"Task"}' \\
      --read-tool searchJiraIssuesUsingJql \\
      --read-args-template '{"jql":"key = {identifier}"}' \\
      --meta-tool listJiraProjectIssueTypesMetadata \\
      --meta-args '{"projectKey":"KERNECTORPROBE"}' \\
      --explicit-map create_work_item=createJiraIssue \\
      --explicit-map discover_issue_types=listJiraProjectIssueTypesMetadata \\
      --explicit-map search_work_items=searchJiraIssuesUsingJql \\
      --out /tmp/live_capture.json

Then run the PoC live path:
  KERNECTOR_649_LIVE_PROBE=1 \\
  KERNECTOR_649_LIVE_CAPTURE_JSON=/tmp/live_capture.json \\
  KERNECTOR_649_LIVE_PROJECT_REF=KERNECTORPROBE \\
  KERNECTOR_649_LIVE_APPROVED_BY=$USER \\
  KERNECTOR_649_LIVE_ISOLATION_CONFIRMED=1 \\
    uv run python docs/spikes/649-external-mcp-execution/poc/run_poc.py
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from spikes.external_mcp_649.sanitizer import sanitize_tools_list, sanitize_value


class McpStdioClient:
    """Minimal MCP JSON-RPC client over stdio (spike-only)."""

    def __init__(self, command: str) -> None:
        self._proc = subprocess.Popen(
            shlex.split(command),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self._next_id = 1
        self._stderr_lines: list[str] = []
        assert self._proc.stdout is not None
        assert self._proc.stdin is not None
        self._reader = threading.Thread(target=self._drain_stderr, daemon=True)
        self._reader.start()

    def _drain_stderr(self) -> None:
        assert self._proc.stderr is not None
        for line in self._proc.stderr:
            # Never echo; keep short ring for diagnostics without secrets.
            scrubbed = re.sub(r"(?i)(token|secret|password|authorization)=\\S+", r"\\1=[REDACTED]", line)
            self._stderr_lines.append(scrubbed[-200:])
            if len(self._stderr_lines) > 20:
                self._stderr_lines.pop(0)

    def close(self) -> None:
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()

    def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        assert self._proc.stdin is not None
        assert self._proc.stdout is not None
        req_id = self._next_id
        self._next_id += 1
        message = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params or {},
        }
        payload = json.dumps(message)
        self._proc.stdin.write(payload + "\n")
        self._proc.stdin.flush()
        deadline = time.time() + 60
        while time.time() < deadline:
            line = self._proc.stdout.readline()
            if not line:
                raise RuntimeError("mcp_stdout_closed")
            line = line.strip()
            if not line:
                continue
            try:
                response = json.loads(line)
            except json.JSONDecodeError:
                continue
            if response.get("id") != req_id:
                # Skip notifications / other ids.
                continue
            if "error" in response:
                raise RuntimeError(f"mcp_error:{response['error']}")
            return response.get("result")
        raise TimeoutError(f"mcp_timeout:{method}")

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        assert self._proc.stdin is not None
        message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        self._proc.stdin.write(json.dumps(message) + "\n")
        self._proc.stdin.flush()


def _extract_identifier(result: Any) -> str | None:
    if not isinstance(result, dict):
        return None
    for key in ("key", "id", "identifier", "workItemId"):
        value = result.get(key)
        if value is not None and str(value).strip():
            return str(value)
    # Nested content blocks some MCP servers use.
    content = result.get("content")
    if isinstance(content, list):
        blob = json.dumps(content)
        match = re.search(r"\b([A-Z][A-Z0-9]+-\d+)\b", blob)
        if match:
            return match.group(1)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-key", required=True)
    parser.add_argument("--server-identity", default="live-mcp-server")
    parser.add_argument("--client-identity", default="reference-stdio-capture")
    parser.add_argument("--out", required=True, help="Output path (outside repo fixtures/)")
    parser.add_argument("--list-only", action="store_true")
    parser.add_argument("--create-tool")
    parser.add_argument("--create-args", default="{}")
    parser.add_argument("--read-tool")
    parser.add_argument("--read-args-template", default="{}")
    parser.add_argument("--meta-tool")
    parser.add_argument("--meta-args", default="{}")
    parser.add_argument(
        "--explicit-map",
        action="append",
        default=[],
        help="operation=tool_name (repeatable)",
    )
    args = parser.parse_args()

    command = os.environ.get("KERNECTOR_649_MCP_COMMAND", "").strip()
    if not command:
        print(
            "BLOCKED: set KERNECTOR_649_MCP_COMMAND to an already-authorized "
            "MCP server launch command (stdio).",
            file=sys.stderr,
        )
        return 2

    out_path = Path(args.out).expanduser()
    if "fixtures" in {part.lower() for part in out_path.parts}:
        print("BLOCKED: refuse writing capture under fixtures/", file=sys.stderr)
        return 2

    client = McpStdioClient(command)
    calls: list[dict[str, Any]] = []
    try:
        client.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": args.client_identity, "version": "649-spike"},
            },
        )
        client.notify("notifications/initialized")
        listed = client.request("tools/list")
        tools = listed.get("tools") if isinstance(listed, dict) else listed
        if not isinstance(tools, list):
            print("FAIL: tools/list did not return a tool array", file=sys.stderr)
            return 1
        tools = sanitize_tools_list(tools)

        if args.list_only:
            package = {
                "live": False,
                "source": "live_tools_list_only",
                "note": "tools/list only — not sufficient for live create verification",
                "tool_key": args.tool_key,
                "server_identity": args.server_identity,
                "client_identity": args.client_identity,
                "tools_list": tools,
                "captured_at": datetime.now(timezone.utc).isoformat(),
            }
            out_path.write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8")
            print(f"Wrote tools/list-only package to {out_path} (not live create verification)")
            return 0

        if not args.create_tool or not args.read_tool:
            print(
                "BLOCKED: full capture requires --create-tool and --read-tool "
                "(or pass a pre-built LIVE_CAPTURE_JSON from your MCP client).",
                file=sys.stderr,
            )
            return 2

        if args.meta_tool:
            meta_args = json.loads(args.meta_args)
            meta_result = client.request(
                "tools/call", {"name": args.meta_tool, "arguments": meta_args}
            )
            calls.append(
                {
                    "tool": args.meta_tool,
                    "arguments": sanitize_value(meta_args),
                    "result": sanitize_value(meta_result),
                    "ok": True,
                }
            )

        create_args = json.loads(args.create_args)
        create_result = client.request(
            "tools/call", {"name": args.create_tool, "arguments": create_args}
        )
        identifier = _extract_identifier(create_result)
        calls.append(
            {
                "tool": args.create_tool,
                "arguments": sanitize_value(create_args),
                "result": sanitize_value(create_result),
                "ok": True,
            }
        )
        if not identifier:
            print(
                "FAIL: could not extract work-item identifier from create result",
                file=sys.stderr,
            )
            return 1

        read_template = args.read_args_template.replace("{identifier}", identifier)
        read_args = json.loads(read_template)
        read_result = client.request(
            "tools/call", {"name": args.read_tool, "arguments": read_args}
        )
        calls.append(
            {
                "tool": args.read_tool,
                "arguments": sanitize_value(read_args),
                "result": sanitize_value(read_result),
                "ok": True,
            }
        )

        mappings: dict[str, str] = {}
        for item in args.explicit_map:
            if "=" not in item:
                print(f"FAIL: bad --explicit-map {item}", file=sys.stderr)
                return 1
            op, tool = item.split("=", 1)
            mappings[op.strip()] = tool.strip()

        package = {
            "live": True,
            "source": "stdio_mcp_capture",
            "tool_key": args.tool_key,
            "server_identity": args.server_identity,
            "client_identity": args.client_identity,
            "operation": "create_work_item",
            "evidence_kind": "observed_mcp_transcript",
            "claimed_identifier": identifier,
            "tools_list": tools,
            "explicit_mappings": mappings,
            "calls": calls,
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "project_ref_hint": os.environ.get("KERNECTOR_649_LIVE_PROJECT_REF"),
        }
        out_path.write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote live capture to {out_path} (identifier={identifier})")
        return 0
    except Exception as exc:  # noqa: BLE001 — spike CLI surface
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
