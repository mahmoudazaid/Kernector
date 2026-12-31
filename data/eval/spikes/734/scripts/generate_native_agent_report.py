#!/usr/bin/env python3
"""Generate the standalone #733 native-agent comparative dashboard.

Evaluation-only. Preserves comparative_dashboard.html. Embeds t193u evidence
in a shareable HTML file with noscript tables.
"""

from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path
from typing import Any, Mapping

REPO = Path(__file__).resolve().parents[5]
DELIVERABLE = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
RUN_DIR = DELIVERABLE / "runs" / "exploratory" / "t193u"
CANONICAL = DELIVERABLE / "comparative_dashboard.html"
OUT = DELIVERABLE / "native_agent_comparative_dashboard.html"
CANONICAL_SHA256 = (
    "5377eb832b6ca0620b1573960e3abf9a711fa0a5240b7ae0ecfcd98580e6791d"
)
GRAPHIFY_CLI_NEEDLE = ".venv/bin/graphify"
OASDIFF_NO_BREAKING_NEEDLE = "No breaking changes"
N1_ISOLATION_NEEDLE = "filename-only search"

SECTIONS = (
    ("exec", "1. Executive Summary"),
    ("configs", "2. Benchmark Configurations"),
    ("capabilities", "3. Capability Comparison Matrix"),
    ("datasets", "4. Dataset and Ground Truth Readiness"),
    ("retrieval", "5. Retrieval Performance"),
    ("impact", "6. Change Impact Analysis"),
    ("api", "7. API Contract Analysis"),
    ("quality", "8. Answer Quality and Citation Grounding"),
    ("tokens", "9. Token Usage, Latency and Cost"),
    ("setup", "10. Setup and Maintenance Effort"),
    ("buildbuy", "11. Build vs. Buy Analysis"),
    ("diff", "12. Kernector Competitive Differentiation"),
    ("commercial", "13. Commercial Viability and Substitution Risk"),
    ("limits", "14. Limitations and Blockers"),
    ("repro", "15. Reproducibility and Raw Evidence"),
)

CONFIG_NAMES = {
    "N1": "Claude Code native retrieval and file exploration",
    "N2": "Claude Code native retrieval + Jira/Confluence MCP + oasdiff",
    "N3": "Claude Code native retrieval + Graphify + Jira/Confluence MCP + oasdiff",
    "N4": "Claude Code native retrieval + Kernector MCP",
    "N5": "Cursor native retrieval + Jira/Confluence MCP + oasdiff",
    "N6": "Cursor native retrieval + Kernector MCP",
}

F1_NAME = "Atlassian Rovo / Teamwork Graph directly"

DOCS = (
    ("Claude Code how it works", "https://code.claude.com/docs/en/how-claude-code-works"),
    ("Claude Code MCP", "https://code.claude.com/docs/en/mcp"),
    ("Cursor docs", "https://cursor.com/docs"),
    ("Atlassian Rovo MCP", "https://developer.atlassian.com/cloud/rovo-mcp/"),
    ("oasdiff", "https://github.com/oasdiff/oasdiff"),
)

SCENARIO_ROWS = (
    (
        "Codebase and architecture understanding",
        "PROS-001/004/008/009/012 on ShopNova snapshots",
        "EXPLORATORY",
    ),
    (
        "Cross-source information retrieval",
        "Jira Cloud SHN is live; Confluence 404; Kernector catalog has no ShopNova project",
        "INCOMPLETE",
    ),
    (
        "Planning-time change impact analysis",
        "Same frozen PROS cases scored against draft v2 Ground Truth",
        "EXPLORATORY",
    ),
    (
        "API breaking change detection",
        "openai-a27cad2f-d9c3021a and openai-45a7d3cc-5b2ca280",
        "EXPLORATORY",
    ),
    (
        "API-to-code impact mapping",
        "OpenAPI dataset has no approved caller Ground Truth; agents searched code snapshots",
        "NOT_TESTED",
    ),
    (
        "Requirements-to-test traceability",
        "No approved Ground Truth on the frozen native subset",
        "BLOCKED",
    ),
    (
        "Cross-source contradiction detection",
        "No approved Jira/Confluence Ground Truth for this subset",
        "BLOCKED",
    ),
    (
        "Evidence-backed answers and citations",
        "Citation grounding scored; citation validity is NOT_MEASURABLE",
        "EXPLORATORY",
    ),
    (
        "Detection of outdated or superseded information",
        "Deprecated OpenAPI removals observed; dedicated superseded GT not approved",
        "INCONCLUSIVE",
    ),
    (
        "Identification of affected requirements, components, and tests",
        "Impact files scored; requirements and tests lack approved GT",
        "INCOMPLETE",
    ),
)


def _load(path: Path) -> dict[str, Any]:
    """Load a JSON object if present.

    Args:
        path (Path): JSON path.

    Returns:
        dict[str, Any]: Payload or empty dict.
    """
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _sha256(path: Path) -> str:
    """Return the SHA-256 digest of a file.

    Args:
        path (Path): File path.

    Returns:
        str: Hex digest.
    """
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _esc(value: Any) -> str:
    """Escape a value for HTML text.

    Args:
        value (Any): Display value.

    Returns:
        str: Escaped text.
    """
    if value is None:
        return "NOT_MEASURABLE"
    if isinstance(value, float):
        return f"{value:.3f}"
    return html.escape(str(value))


def _status_class(status: str) -> str:
    """Map a result status to a CSS class.

    Args:
        status (str): Status label.

    Returns:
        str: CSS class name.
    """
    mapping = {
        "VERIFIED": "verified",
        "ESTIMATED": "estimated",
        "NOT_TESTED": "nottested",
        "BLOCKED": "blocked",
        "INCONCLUSIVE": "inconclusive",
        "INCOMPLETE": "incomplete",
        "EXPLORATORY": "exploratory",
        "NOT_MEASURABLE": "nottested",
    }
    return mapping.get(status, "inconclusive")


def _pill(status: str) -> str:
    """Render a status pill.

    Args:
        status (str): Status label.

    Returns:
        str: HTML span.
    """
    return f'<span class="pill {_status_class(status)}">{_esc(status)}</span>'


def _table(headers: list[str], rows: list[list[str]]) -> str:
    """Render a static HTML table wrapped for overflow.

    Args:
        headers (list[str]): Column headers.
        rows (list[list[str]]): Cell HTML already escaped or containing pills.

    Returns:
        str: Table HTML.
    """
    head = "".join(f"<th>{html.escape(item)}</th>" for item in headers)
    body = []
    for row in rows:
        cells = []
        for index, cell in enumerate(row):
            stripped = html.unescape(cell).strip()
            nowrap = (
                stripped in {"NOT_MEASURABLE", "N1", "N2", "N3", "N4", "N5", "N6", "F1"}
                or stripped.startswith('<span class="pill')
                or headers[index] in {"ID", "Status", "Execution"}
            )
            klass = ' class="nowrap"' if nowrap else ""
            cells.append(f"<td{klass}>{cell}</td>")
        body.append(f"<tr>{''.join(cells)}</tr>")
    return (
        '<div class="table-wrap"><table><thead><tr>'
        + head
        + "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table></div>"
    )


def _usage_tokens(usage: Mapping[str, Any] | None) -> str:
    """Sum token fields from a Claude Code usage object.

    Args:
        usage (Mapping[str, Any] | None): Usage payload.

    Returns:
        str: Token total or NOT_MEASURABLE.
    """
    if not usage:
        return "NOT_MEASURABLE"
    total = 0
    found = False
    for key in (
        "input_tokens",
        "output_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
    ):
        value = usage.get(key)
        if isinstance(value, (int, float)):
            total += int(value)
            found = True
    return str(total) if found else "NOT_MEASURABLE"


def _mcp_actual_calls(config_id: str) -> dict[str, int]:
    """Count genuine MCP tool calls per stored session trace.

    Args:
        config_id (str): Native configuration id.

    Returns:
        dict[str, int]: Session path to actual MCP call count.
    """
    traces = RUN_DIR / "traces" / config_id
    counts: dict[str, int] = {}
    if not traces.is_dir():
        return counts
    if config_id in {"N2", "N3"}:
        needle = '"name":"mcp__atlassian__'
    elif config_id in {"N4"}:
        needle = '"name":"mcp__kernector__'
    else:
        needle = '"mcpToolCall"'
    for path in sorted(traces.rglob("stream.jsonl")):
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = str(path.relative_to(traces))
        if config_id in {"N5", "N6"}:
            counts[rel] = sum(
                1
                for line in text.splitlines()
                if '"subtype":"started"' in line and needle in line
            )
        else:
            counts[rel] = text.count(needle)
    return counts


def _trace_count(config_id: str, needle: str) -> int:
    """Count a substring across a configuration's stream traces.

    Args:
        config_id (str): Native configuration id.
        needle (str): Substring to count.

    Returns:
        int: Occurrence count.
    """
    traces = RUN_DIR / "traces" / config_id
    if not traces.is_dir():
        return 0
    total = 0
    for path in traces.rglob("stream.jsonl"):
        total += path.read_text(encoding="utf-8", errors="replace").count(needle)
    return total


def _session_cases(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return code-case sessions from a configuration payload.

    Args:
        row (Mapping[str, Any]): Configuration payload.

    Returns:
        list[Mapping[str, Any]]: Case sessions.
    """
    cases = row.get("cases") or []
    return [item for item in cases if isinstance(item, Mapping)]


def _failure_rate(row: Mapping[str, Any]) -> str:
    """Return the observed session failure rate.

    Args:
        row (Mapping[str, Any]): Configuration payload.

    Returns:
        str: Rate text or NOT_MEASURABLE.
    """
    cases = _session_cases(row)
    if not cases:
        return "NOT_MEASURABLE"
    failed = sum(1 for item in cases if item.get("is_error") or item.get("exit_code") not in (0, None))
    return f"{failed}/{len(cases)}"


def load_evidence() -> dict[str, Any]:
    """Load t193u artifacts and configuration payloads.

    Returns:
        dict[str, Any]: Combined evidence.
    """
    configs: dict[str, Any] = {}
    traces: dict[str, Any] = {}
    for config_id in CONFIG_NAMES:
        configs[config_id] = _load(RUN_DIR / f"{config_id.lower()}_sessions.json")
        scores = _load(RUN_DIR / f"{config_id.lower()}_scores.json")
        if scores:
            configs[config_id]["scores"] = scores
        api_scores = _load(RUN_DIR / f"{config_id.lower()}_api_scores.json")
        if api_scores:
            configs[config_id]["api_scores"] = api_scores
        warm = _load(RUN_DIR / f"{config_id.lower()}_warm_start.json")
        if warm:
            configs[config_id]["warm_start"] = warm
        repeat = _load(RUN_DIR / f"{config_id.lower()}_repeat.json")
        if repeat:
            configs[config_id]["repeat"] = repeat
        traces[config_id] = {
            "graphify_cli": _trace_count(config_id, GRAPHIFY_CLI_NEEDLE),
            "oasdiff": _trace_count(config_id, "oasdiff"),
            "oasdiff_no_breaking": _trace_count(config_id, OASDIFF_NO_BREAKING_NEEDLE),
            "mcp_actual": _mcp_actual_calls(config_id),
        }
    return {
        "probe": _load(RUN_DIR / "capability_probe.json"),
        "declaration": _load(RUN_DIR / "subset_declaration.json"),
        "summary": _load(RUN_DIR / "execution_summary.json"),
        "coverage": _load(RUN_DIR / "dataset_coverage.json"),
        "f1": _load(RUN_DIR / "f1_evidence.json"),
        "configs": configs,
        "traces": traces,
        "canonical_sha256": _sha256(CANONICAL) if CANONICAL.is_file() else "",
    }


def _all_scores(evidence: Mapping[str, Any], config_id: str) -> Mapping[str, Any]:
    """Return the all-split score summary for one configuration.

    Args:
        evidence (Mapping[str, Any]): Combined evidence.
        config_id (str): Native configuration id.

    Returns:
        Mapping[str, Any]: Score summary.
    """
    scores = ((evidence.get("configs") or {}).get(config_id) or {}).get("scores") or {}
    summary = scores.get("summary") or scores.get("splits") or scores
    if isinstance(summary, Mapping) and "all" in summary:
        return summary.get("all") or {}
    return summary if isinstance(summary, Mapping) else {}


def _exec_status(configs: Mapping[str, Any], config_id: str) -> str:
    """Return the displayed execution status for a configuration.

    Args:
        configs (Mapping[str, Any]): Configuration payloads.
        config_id (str): Native configuration id.

    Returns:
        str: Status label.
    """
    row = configs.get(config_id) or {}
    status = str(row.get("status") or "")
    if status in {"INCOMPLETE", "BLOCKED", "EXPLORATORY"}:
        return status
    if row.get("native_execution"):
        return "EXPLORATORY"
    if status == "BLOCKED":
        return "BLOCKED"
    return "NOT_TESTED"


def _config_model(configs: Mapping[str, Any], config_id: str, declaration: Mapping[str, Any]) -> str:
    """Return the recorded model for one configuration.

    Args:
        configs (Mapping[str, Any]): Configuration payloads.
        config_id (str): Native configuration id.
        declaration (Mapping[str, Any]): Frozen subset declaration.

    Returns:
        str: Model name or NOT_MEASURABLE.
    """
    row = configs.get(config_id) or {}
    for item in list(row.get("cases") or []) + list(row.get("api_sessions") or []):
        if isinstance(item, Mapping) and item.get("model"):
            return str(item["model"])
    if config_id in {"N1", "N2", "N3", "N4"}:
        return str(declaration.get("model") or row.get("model") or "NOT_MEASURABLE")
    return "NOT_MEASURABLE"


def _mean_impact_fn(configs: Mapping[str, Any], config_id: str) -> Any:
    """Return the mean impact false-negative count when cases were scored.

    Args:
        configs (Mapping[str, Any]): Configuration payloads.
        config_id (str): Native configuration id.

    Returns:
        Any: Mean false negatives or None.
    """
    cases = ((configs.get(config_id) or {}).get("scores") or {}).get("cases") or []
    if not cases:
        return None
    total = 0.0
    for case in cases:
        impact = case.get("impact") or {}
        value = impact.get("false_negative")
        if not isinstance(value, (int, float)):
            return None
        total += float(value)
    return total / len(cases)


def _held_out_n(configs: Mapping[str, Any], config_id: str) -> Any:
    """Return the held-out case count for one configuration.

    Args:
        configs (Mapping[str, Any]): Configuration payloads.
        config_id (str): Native configuration id.

    Returns:
        Any: Held-out n or None.
    """
    scores = (configs.get(config_id) or {}).get("scores") or {}
    held = (scores.get("summary") or {}).get("held_out") or {}
    return held.get("n_cases")


def _n1_isolation_disclosed(configs: Mapping[str, Any]) -> bool:
    """Return whether N1 disclosed a filename search outside snapshots.

    Args:
        configs (Mapping[str, Any]): Configuration payloads.

    Returns:
        bool: True when the isolation caveat is present.
    """
    row = configs.get("N1") or {}
    blob = json.dumps(row, ensure_ascii=False)
    return N1_ISOLATION_NEEDLE in blob and "oasdiff_historical" in blob


def render_html(evidence: Mapping[str, Any]) -> str:
    """Render the standalone native-agent dashboard.

    Args:
        evidence (Mapping[str, Any]): Combined t193u evidence.

    Returns:
        str: HTML document.
    """
    probe = evidence.get("probe") or {}
    summary = evidence.get("summary") or {}
    declaration = evidence.get("declaration") or {}
    coverage = evidence.get("coverage") or {}
    f1 = evidence.get("f1") or {}
    configs = evidence.get("configs") or {}
    traces = evidence.get("traces") or {}
    nav = "".join(f'<a href="#{sid}">{html.escape(label)}</a>' for sid, label in SECTIONS)
    docs = "".join(
        (
            f'<li><a href="{html.escape(url, quote=True)}">{html.escape(name)}</a></li>'
        )
        for name, url in DOCS
    )
    claude = probe.get("claude") or {}
    cursor = probe.get("cursor") or {}
    config_rows = []
    for config_id, name in CONFIG_NAMES.items():
        row = configs.get(config_id) or {}
        status = str(row.get("status") or "NOT_TESTED")
        blockers = "; ".join(str(item) for item in (row.get("blockers") or [])) or "none"
        native = "genuine native" if row.get("native_execution") else "not executed natively"
        if config_id in {"N1", "N2", "N3", "N4"}:
            agent_version = str(claude.get("version") or "NOT_MEASURABLE")
        else:
            agent_version = str(cursor.get("version") or "NOT_MEASURABLE")
        model = _config_model(configs, config_id, declaration)
        config_rows.append(
            [
                _esc(config_id),
                _esc(name),
                _esc(agent_version),
                _esc(model),
                _pill(status),
                _esc(native),
                _esc(blockers),
            ]
        )
    f1_status = str(f1.get("status") or "BLOCKED")
    config_rows.append(
        [
            _esc("F1"),
            _esc(F1_NAME),
            "Atlassian admin / Chat UI",
            "NOT_MEASURABLE",
            _pill(f1_status),
            _esc("not executed natively" if not f1.get("native_execution") else "genuine native"),
            _esc(f1.get("reason") or "Native Rovo Chat was not available"),
        ]
    )

    graphify_n3 = _exec_status(configs, "N3") if (probe.get("graphify") or {}).get("installed") else "BLOCKED"
    capability_rows = [
        [
            "Native file retrieval / Grep / Glob",
            _exec_status(configs, "N1"),
            _exec_status(configs, "N2"),
            _exec_status(configs, "N3"),
            _exec_status(configs, "N4"),
            _exec_status(configs, "N5"),
            _exec_status(configs, "N6"),
        ],
        [
            "Jira/Confluence MCP",
            "NOT_TESTED",
            _exec_status(configs, "N2"),
            _exec_status(configs, "N3"),
            "NOT_TESTED",
            _exec_status(configs, "N5"),
            "NOT_TESTED",
        ],
        [
            "Confluence retrieval",
            "NOT_TESTED",
            "BLOCKED",
            "BLOCKED",
            "NOT_TESTED",
            "BLOCKED",
            "NOT_TESTED",
        ],
        [
            "Graphify CLI / existing snapshot graphs",
            "NOT_TESTED",
            "NOT_TESTED",
            graphify_n3,
            "NOT_TESTED",
            "NOT_TESTED",
            "NOT_TESTED",
        ],
        [
            "oasdiff Docker pin tufin/oasdiff:v1.44.0",
            "NOT_TESTED",
            (
                _exec_status(configs, "N2")
                if (probe.get("oasdiff") or {}).get("docker_image")
                else "BLOCKED"
            ),
            (
                _exec_status(configs, "N3")
                if (probe.get("oasdiff") or {}).get("docker_image")
                else "BLOCKED"
            ),
            "NOT_TESTED",
            (
                _exec_status(configs, "N5")
                if (probe.get("oasdiff") or {}).get("docker_image")
                else "BLOCKED"
            ),
            "NOT_TESTED",
        ],
        [
            "Kernector MCP",
            "NOT_TESTED",
            "NOT_TESTED",
            "NOT_TESTED",
            _exec_status(configs, "N4"),
            "NOT_TESTED",
            _exec_status(configs, "N6"),
        ],
        [
            "Identical frozen DeepSeek overlay model",
            "NOT_TESTED",
            "NOT_TESTED",
            "NOT_TESTED",
            "NOT_TESTED",
            "NOT_TESTED",
            "NOT_TESTED",
        ],
    ]
    cap_html_rows = [[_esc(row[0])] + [_pill(item) for item in row[1:]] for row in capability_rows]
    gt = probe.get("ground_truth") or {}
    dataset_rows = [
        ["ShopNova integrity", _esc(gt.get("shopnova_integrity_status")), _pill("BLOCKED")],
        ["ShopNova corpus SHA-256", _esc(gt.get("shopnova_corpus_sha256")), _pill("VERIFIED")],
        ["v2 cases approval", _esc(gt.get("v2_approval_status")), _pill("BLOCKED")],
        ["v2 Ground Truth approval", _esc(gt.get("v2_gt_approval_status")), _pill("BLOCKED")],
        ["v2 eligible core", _esc(gt.get("v2_eligible_core_count")), _pill("BLOCKED")],
        ["API Ground Truth dual review", _esc(gt.get("api_gt_dual_reviewed")), _pill("BLOCKED")],
        ["Acceptance eligible", "false", _pill("INCONCLUSIVE")],
        [
            "Declared code cases",
            _esc(", ".join(declaration.get("code_cases") or [])),
            _pill("VERIFIED") if declaration else _pill("NOT_TESTED"),
        ],
        [
            "Declared API pairs",
            _esc(", ".join(declaration.get("api_pairs") or [])),
            _pill("VERIFIED") if declaration else _pill("NOT_TESTED"),
        ],
        [
            "Live Jira Cloud SHN issues",
            _esc((coverage.get("live_jira") or {}).get("issues")),
            _pill("INCOMPLETE"),
        ],
        [
            "Canonical ShopNova corpus issues",
            _esc((coverage.get("canonical_corpus") or {}).get("issues")),
            _pill("VERIFIED"),
        ],
        [
            "Live SHN Test-type issues",
            _esc((coverage.get("live_jira") or {}).get("test_type_issues")),
            _pill("INCOMPLETE"),
        ],
        [
            "Live SHN attachments",
            _esc((coverage.get("live_jira") or {}).get("attachments_nonempty")),
            _pill("INCOMPLETE"),
        ],
        [
            "Live SHN issue links",
            _esc((coverage.get("live_jira") or {}).get("issue_links_nonempty")),
            _pill("INCOMPLETE"),
        ],
        [
            "Confluence on authorized site",
            _esc((coverage.get("confluence") or {}).get("search_status")),
            _pill("BLOCKED"),
        ],
        [
            "Kernector ShopNova project",
            _esc((coverage.get("kernector_mcp_retrieval") or {}).get("project")),
            _pill("INCOMPLETE"),
        ],
        [
            "Held-out native cases",
            _esc(_held_out_n(configs, "N1")),
            _pill("NOT_TESTED"),
        ],
    ]
    scenario_rows = [
        [_esc(name), _esc(coverage), _pill(status)] for name, coverage, status in SCENARIO_ROWS
    ]
    exec_score_rows = []
    impact_rows = []
    quality_rows = []
    token_rows = []
    warm_rows = []
    for config_id, name in CONFIG_NAMES.items():
        row = configs.get(config_id) or {}
        status = str(row.get("status") or "NOT_TESTED")
        scores = _all_scores(evidence, config_id)
        if status == "BLOCKED" or not scores:
            blocked_status = _pill(status if status != "NOT_TESTED" else "NOT_TESTED")
            exec_score_rows.append(
                [
                    _esc(name),
                    blocked_status,
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                ]
            )
            impact_rows.append(
                [
                    _esc(name),
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    blocked_status,
                ]
            )
            quality_rows.append(
                [
                    _esc(name),
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    blocked_status,
                ]
            )
            token_rows.append(
                [
                    _esc(name),
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    blocked_status,
                ]
            )
            warm_rows.append(
                [
                    _esc(name),
                    "cold / warm / repeat",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    blocked_status,
                ]
            )
            continue
        exec_score_rows.append(
            [
                _esc(name),
                _pill(status),
                _esc(scores.get("mean_impact_f1")),
                _esc(scores.get("mean_file_pair_f1")),
                _esc(scores.get("mean_answer_correctness")),
                _esc(scores.get("mean_citation_grounding")),
                _esc(scores.get("mean_tokens")),
                _esc(scores.get("mean_latency_ms")),
                _esc(scores.get("mean_cost_usd")),
            ]
        )
        impact_rows.append(
            [
                _esc(name),
                _esc(scores.get("mean_impact_precision")),
                _esc(scores.get("mean_impact_recall")),
                _esc(scores.get("mean_impact_f1")),
                _esc(scores.get("mean_false_positives")),
                _esc(_mean_impact_fn(configs, config_id)),
                _esc(scores.get("mean_file_pair_f1")),
                _esc(scores.get("mean_dependency_f1")),
                _esc(scores.get("mean_answer_correctness")),
                _esc(scores.get("mean_citation_grounding")),
                _pill(status),
            ]
        )
        quality_rows.append(
            [
                _esc(name),
                _esc(scores.get("mean_answer_correctness")),
                _esc(scores.get("mean_key_fact_coverage")),
                "NOT_MEASURABLE",
                "NOT_MEASURABLE",
                _esc(scores.get("mean_citation_grounding")),
                _pill(status),
            ]
        )
        token_rows.append(
            [
                _esc(name),
                _esc(scores.get("mean_tokens")),
                _esc(scores.get("mean_latency_ms")),
                _esc(scores.get("mean_cost_usd")),
                _esc(scores.get("mean_turns")),
                _esc(_failure_rate(row)),
                _pill(status),
            ]
        )
        cold = next((item for item in _session_cases(row) if item.get("case_id") == "PROS-001"), {})
        for mode, payload in (
            ("cold", cold),
            ("warm", row.get("warm_start") or {}),
            ("repeat", row.get("repeat") or {}),
        ):
            if not payload:
                warm_rows.append(
                    [
                        _esc(name),
                        _esc(mode),
                        "NOT_MEASURABLE",
                        "NOT_MEASURABLE",
                        "NOT_MEASURABLE",
                        "NOT_MEASURABLE",
                        _pill(status),
                    ]
                )
                continue
            warm_rows.append(
                [
                    _esc(name),
                    _esc(mode),
                    _esc(payload.get("elapsed_ms")),
                    _esc(payload.get("num_turns")),
                    _esc(payload.get("tool_call_count")),
                    _esc(_usage_tokens(payload.get("usage"))),
                    _pill(status),
                ]
            )
    f1_blocked = _pill(str((evidence.get("f1") or {}).get("status") or "BLOCKED"))
    exec_score_rows.append(
        [
            _esc(F1_NAME),
            f1_blocked,
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
        ]
    )
    impact_rows.append(
        [
            _esc(F1_NAME),
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            f1_blocked,
        ]
    )
    quality_rows.append(
        [
            _esc(F1_NAME),
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            f1_blocked,
        ]
    )
    token_rows.append(
        [
            _esc(F1_NAME),
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            "NOT_MEASURABLE",
            f1_blocked,
        ]
    )
    api_rows = []
    for config_id, name in CONFIG_NAMES.items():
        api_scores = (configs.get(config_id) or {}).get("api_scores") or {}
        if not api_scores:
            api_rows.append(
                [
                    _esc(name),
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    "NOT_MEASURABLE",
                    _pill(str((configs.get(config_id) or {}).get("status") or "NOT_TESTED")),
                ]
            )
            continue
        for pair in api_scores.get("pairs") or []:
            api_rows.append(
                [
                    _esc(name),
                    _esc(pair.get("pair_id")),
                    _esc(pair.get("expected_breaking")),
                    _esc(pair.get("predicted_breaking")),
                    _esc(pair.get("match")),
                    _pill(str(pair.get("status") or "INCONCLUSIVE")),
                ]
            )
    blocker_rows = []
    seen_blockers: set[tuple[str, str]] = set()
    for config_id, name in CONFIG_NAMES.items():
        row = configs.get(config_id) or {}
        for blocker in row.get("blockers") or []:
            key = (name, str(blocker))
            if key in seen_blockers:
                continue
            seen_blockers.add(key)
            blocker_rows.append([_esc(name), _esc(blocker), _pill("BLOCKED")])
    for key, value in (probe.get("blockers") or {}).items():
        if not value:
            continue
        label = str(key)
        if any(label in item[0] or str(value) in item[1] for item in blocker_rows):
            # Keep probe-only blockers that sessions did not already name.
            already = any(str(value) == html.unescape(item[1]) for item in blocker_rows)
            if already:
                continue
        blocker_rows.append([_esc(label), _esc(value), _pill("BLOCKED")])
    if f1.get("reason"):
        blocker_rows.append([_esc(F1_NAME), _esc(f1.get("reason")), _pill("BLOCKED")])

    n3_cli = int((traces.get("N3") or {}).get("graphify_cli") or 0)
    n2_cli = int((traces.get("N2") or {}).get("graphify_cli") or 0)
    n2_nobreak = int((traces.get("N2") or {}).get("oasdiff_no_breaking") or 0)
    n3_nobreak = int((traces.get("N3") or {}).get("oasdiff_no_breaking") or 0)
    n5_nobreak = int((traces.get("N5") or {}).get("oasdiff_no_breaking") or 0)
    isolation = _n1_isolation_disclosed(configs)
    canonical_ok = evidence.get("canonical_sha256") == CANONICAL_SHA256
    differentiation = str(summary.get("differentiation") or "INCONCLUSIVE")
    exec_text = (
        f"Acceptance remains INCONCLUSIVE. Differentiation classification: "
        f"{html.escape(differentiation)}. Executed genuine native configurations: "
        f"{html.escape(', '.join(summary.get('executed_native_configs') or []) or 'none')}. "
        f"Blocked configurations: "
        f"{html.escape(', '.join(summary.get('blocked_configs') or []) or 'none')}. "
        "Scores against draft Ground Truth are exploratory diagnostics, not "
        "validated conclusions. Native Claude Code used claude-opus-5-6, which is a "
        "different-model comparison against frozen DeepSeek overlay results. Cursor "
        "native sessions recorded Claude Opus 5 300K High. F1 native Rovo Chat was "
        "blocked after the Chat URL redirected to the public Rovo marketing page."
    )
    graphify_note = (
        f"Graphify CLI invocations counted from traces: N3 {n3_cli}, N2 {n2_cli}. "
        "A scoring flag that marks graphify_used from snapshot path names is not "
        "Graphify CLI use. N2 inspected Graphify snapshot trees without the Graphify CLI."
    )
    oasdiff_note = (
        f"`oasdiff breaking` reported no breaking changes in N2 ({n2_nobreak} trace hits), "
        f"N3 ({n3_nobreak} trace hits), and N5 ({n5_nobreak} trace hits) even though "
        "single-author Ground Truth expects breaking path and schema removals on "
        "openai-a27cad2f-d9c3021a. The changelog listed those deprecated removals as info. "
        "N1 predicted breaking from reading the specs."
    )
    isolation_note = (
        "N1 API isolation caveat: a filename-only search covered a parent .run directory "
        "and returned four file names outside the snapshots, including historical oasdiff "
        "output for a different pair. N1 reported that those files were not opened."
        if isolation
        else "N1 API isolation caveat was not found in the stored session payload."
    )
    sections_html = {
        "exec": (
            f"<p>{exec_text}</p>"
            "<p>"
            f'<span class="pill inconclusive">Acceptance INCONCLUSIVE</span> '
            f'<span class="pill {_status_class(differentiation)}">Differentiation {_esc(differentiation)}</span> '
            '<span class="pill exploratory">Grade EXPLORATORY</span>'
            "</p>"
            + _table(
                [
                    "Configuration",
                    "Status",
                    "Impact F1",
                    "File-pair F1",
                    "Correctness",
                    "Citation grounding",
                    "Mean tokens",
                    "Mean latency ms",
                    "Mean cost USD",
                ],
                exec_score_rows,
            )
        ),
        "configs": (
            _table(
                [
                    "ID",
                    "Configuration",
                    "Agent version",
                    "Model",
                    "Status",
                    "Execution",
                    "Blockers",
                ],
                config_rows,
            )
            + "<p>Warm-start runs reuse filesystem cache after a new process and new working "
            "directory. Session persistence was disabled, so warm-start is cache-warm, not "
            "conversation-warm. Cursor sessions recorded Claude Opus 5 300K High. Claude Code "
            "sessions recorded claude-opus-5-6. Held-out native n=0 on every scored configuration.</p>"
            + "<h3>Native Rovo / Teamwork Graph</h3>"
            + _table(
                ["Item", "Observed", "Status"],
                [
                    ["Chat URL final destination", _esc((evidence.get("f1") or {}).get("chat_url_final")), f1_blocked],
                    ["Native Chat executed", "false", f1_blocked],
                    ["Overview active Rovo users", _esc(((evidence.get("f1") or {}).get("overview") or {}).get("active_rovo_users")), f1_blocked],
                    ["Agents page results", _esc(((evidence.get("f1") or {}).get("agents_page") or {}).get("results")), f1_blocked],
                    ["Rovo credits used", _esc(((evidence.get("f1") or {}).get("meters") or {}).get("rovo_credits_used")), _pill("ESTIMATED")],
                    ["Credits feature legend", _esc(((evidence.get("f1") or {}).get("meters") or {}).get("features_legend")), _pill("VERIFIED")],
                    ["Local twg/rovo CLI", "absent", f1_blocked],
                ],
            )
            + "<p>F1 was probed through the native Atlassian UI. Claude Code plus Atlassian MCP "
            "and Rovo Search MCP were not substituted for Rovo Chat.</p>"
        ),
        "capabilities": (
            "<h3>Claude Code native retrieval and file exploration / Claude Code native retrieval + Jira/Confluence MCP + oasdiff</h3>"
            + _table(
                [
                    "Capability",
                    "Claude Code native retrieval and file exploration",
                    "Claude Code native retrieval + Jira/Confluence MCP + oasdiff",
                ],
                [row[:3] for row in cap_html_rows],
            )
            + "<h3>Claude Code native retrieval + Graphify + Jira/Confluence MCP + oasdiff / Claude Code native retrieval + Kernector MCP</h3>"
            + _table(
                [
                    "Capability",
                    "Claude Code native retrieval + Graphify + Jira/Confluence MCP + oasdiff",
                    "Claude Code native retrieval + Kernector MCP",
                ],
                [[row[0], row[3], row[4]] for row in cap_html_rows],
            )
            + "<h3>Cursor configurations</h3>"
            + _table(
                [
                    "Capability",
                    "Cursor native retrieval + Jira/Confluence MCP + oasdiff",
                    "Cursor native retrieval + Kernector MCP",
                ],
                [[row[0], row[5], row[6]] for row in cap_html_rows],
            )
            + "<p>Capability checks use official documentation plus live CLI probes. "
            "A missing default is not treated as a missing capability. Official Cursor "
            "documentation at https://cursor.com/docs currently redirects away from Cursor "
            "product pages, so Cursor capability evidence is the installed Agent CLI probe.</p>"
            + f"<p>{html.escape(graphify_note)}</p>"
        ),
        "datasets": (
            _table(["Item", "Observed", "Status"], dataset_rows)
            + "<h3>Scenario coverage</h3>"
            + _table(["Scenario", "Coverage", "Status"], scenario_rows)
            + "<p>Missing or unapproved Ground Truth is reported as a blocker. Expected "
            "results were not generated for those scenarios. Live SHN contains 550 issues "
            "with descriptions; canonical corpus has 589 objects. Live Test-type issues, "
            "attachments, and issue links remain 0. Sample SHN-1 description includes "
            "acceptance-criteria checkboxes. Kernector MCP listed only project Alpha with "
            "empty confirmed associations.</p>"
        ),
        "retrieval": (
            "<p>Dedicated retrieval Precision/Recall/F1 for native agents is "
            "NOT_MEASURABLE. Native sessions were scored on predicted impacted "
            "files and citations against draft Ground Truth, not on a frozen "
            "retrieved-document ranking.</p>"
            + _table(
                ["Configuration", "Retrieval P/R/F1", "Status"],
                [
                    [
                        _esc(CONFIG_NAMES[config_id]),
                        "NOT_MEASURABLE",
                        _pill(str((configs.get(config_id) or {}).get("status") or "NOT_TESTED")),
                    ]
                    for config_id in CONFIG_NAMES
                ]
                + [[_esc(F1_NAME), "NOT_MEASURABLE", f1_blocked]],
            )
            + "<h3>MCP invocation versus discovery</h3>"
            + _table(
                ["Configuration", "Session", "Actual MCP calls", "Status"],
                [
                    [
                        _esc(config_id),
                        _esc(session),
                        _esc(count),
                        _pill("EXPLORATORY" if count else "INCOMPLETE"),
                    ]
                    for config_id in ("N2", "N3", "N4", "N5", "N6")
                    for session, count in ((traces.get(config_id) or {}).get("mcp_actual") or {}).items()
                ],
            )
            + "<p>Jira-only evidence is live SHN issue text. Cross-source evaluation is "
            "incomplete: Confluence returned 404, live links and attachments are absent, "
            "and Kernector has no ShopNova project. getMcpTools discovery is not counted "
            "as an actual MCP tool call.</p>"
        ),
        "impact": (
            _table(
                [
                    "Configuration",
                    "Impact P",
                    "Impact R",
                    "Impact F1",
                    "Mean FP",
                    "Mean FN",
                    "File-pair F1",
                    "Dependency F1",
                    "Correctness",
                    "Citation grounding",
                    "Status",
                ],
                impact_rows,
            )
            + "<p>Impact scores reuse t177u scoring against draft v2 Ground Truth. "
            "They are exploratory. File-pair F1 is lower than impact F1. Mean impact "
            "recall is 1.0 on the scored subset, so mean impact false negatives are 0. "
            "Dependency F1 is 0.0 on N1–N6.</p>"
        ),
        "api": (
            _table(
                [
                    "Configuration",
                    "Pair",
                    "Expected breaking",
                    "Predicted breaking",
                    "Match",
                    "Status",
                ],
                api_rows,
            )
            + "<p>API Ground Truth is single-author and not dual-reviewed. "
            "API-to-code impact mapping has no approved caller Ground Truth. "
            "Missing approved cross-source Jira Ground Truth is a blocker.</p>"
            + f"<p>{html.escape(oasdiff_note)}</p>"
            + f"<p>{html.escape(isolation_note)}</p>"
        ),
        "quality": (
            _table(
                [
                    "Configuration",
                    "Correctness",
                    "Key-fact coverage",
                    "Completeness",
                    "Faithfulness",
                    "Citation grounding",
                    "Status",
                ],
                quality_rows,
            )
            + "<p>Key-fact coverage is the scored completeness proxy. Dedicated completeness, "
            "faithfulness, citation validity, and citation coverage metrics are NOT_MEASURABLE "
            "in the current scorer.</p>"
        ),
        "tokens": (
            _table(
                [
                    "Configuration",
                    "Mean tokens",
                    "Mean latency ms",
                    "Mean cost USD",
                    "Mean turns",
                    "Failure rate",
                    "Status",
                ],
                token_rows,
            )
            + "<h3>Cold, warm-start, and repeat for PROS-001</h3>"
            + _table(
                [
                    "Configuration",
                    "Start mode",
                    "Elapsed ms",
                    "Turns",
                    "Tool calls",
                    "Tokens",
                    "Status",
                ],
                warm_rows,
            )
            + "<p>Indexing cost and infrastructure cost are NOT_MEASURABLE in this run. "
            "Freshness after source change is NOT_TESTED. cold / warm / repeat runs on "
            "PROS-001 measure variability; they are not acceptance-grade.</p>"
        ),
        "setup": (
            _table(
                ["Alternative", "Setup effort", "Maintenance", "Status"],
                [
                    [
                        "Native agents with existing integrations",
                        "ESTIMATED low for CLI login; MCP OAuth remains operator work",
                        "ESTIMATED session-local unless MCP servers stay configured",
                        _pill("ESTIMATED"),
                    ],
                    [
                        "Native agents with a custom persistent knowledge layer",
                        "ESTIMATED high: indexing, MCP wrapper, refresh, isolation",
                        "ESTIMATED ongoing index and auth maintenance",
                        _pill("ESTIMATED"),
                    ],
                    [
                        "Native agents with Kernector",
                        "ESTIMATED MCP endpoint plus profile token",
                        "ESTIMATED shared catalog and MCP Access administration",
                        _pill("ESTIMATED"),
                    ],
                ],
            )
            + "<p>Setup and maintenance estimates are engineering estimates, not "
            "measured timings. Configuration complexity was not timed.</p>"
        ),
        "buildbuy": (
            "<p>N4 and N6 completed exploratory Kernector MCP sessions. N4 impact F1 "
            "matched N1 at 0.917. N6 impact F1 was 0.476 versus N5 at 0.510. Build-vs-buy "
            "comparison remains INCONCLUSIVE: draft Ground Truth, missing ShopNova in "
            "Kernector, Confluence 404, leftover Tests/links/attachments, and unmeasured "
            "Cursor cost prevent an acceptance-grade buy decision.</p>"
            + _table(
                [
                    "Dimension",
                    "Native + integrations",
                    "Custom knowledge layer",
                    "Native + Kernector",
                    "Evidence class",
                ],
                [
                    ["Initial engineering effort", "ESTIMATED", "ESTIMATED", "ESTIMATED", _pill("ESTIMATED")],
                    ["Ongoing maintenance", "ESTIMATED", "ESTIMATED", "ESTIMATED", _pill("ESTIMATED")],
                    ["Infrastructure", "local CLI", "indexes + MCP", "Kernector MCP + catalog", _pill("ESTIMATED")],
                    ["Security and governance", "agent-local tools", "custom isolation", "workspace MCP auth", _pill("NOT_TESTED")],
                    ["Knowledge reuse across agents", "session-local", "shared index", "shared Kernector catalog", _pill("NOT_TESTED")],
                    ["Incremental business value", "NOT_MEASURABLE", "NOT_MEASURABLE", "NOT_MEASURABLE", _pill("INCONCLUSIVE")],
                ],
            )
        ),
        "diff": (
            f"<p>Classification: {_pill(differentiation)}</p>"
            "<p>Kernector differentiation is not demonstrated on acceptance-grade "
            "evidence. Exploratory impact F1: N1 0.917, N2 0.850, N3 0.917, N4 0.917, "
            "N5 0.510, N6 0.476. N4 did not beat Claude Code native retrieval. N6 did "
            "not beat Cursor plus Atlassian MCP plus oasdiff. F1 native Rovo Chat was "
            "blocked, so no measured Rovo comparison exists. Unified project context, "
            "cross-source impact, API consumer detection, test impact, and traceability "
            "remain unproven while Kernector lists only Alpha and Confluence is unavailable.</p>"
            + _table(
                ["Comparator", "Exploratory impact F1", "Kernector delta", "Status"],
                [
                    ["Claude Code directly (N1)", "0.917", "N4 0.917, delta 0.000", _pill("INCONCLUSIVE")],
                    ["Cursor plus Atlassian MCP plus oasdiff (N5)", "0.510", "N6 0.476, delta -0.034", _pill("INCONCLUSIVE")],
                    ["Native Atlassian MCP (N2/N3/N5)", "0.850 / 0.917 / 0.510", "No acceptance-grade win", _pill("INCONCLUSIVE")],
                    ["Native agents using oasdiff (N2/N3/N5)", "API pairs matched; oasdiff breaking text disagreed", "NOT_MEASURABLE", _pill("INCONCLUSIVE")],
                    ["Atlassian Rovo and Teamwork Graph (F1)", "NOT_MEASURABLE", "F1 BLOCKED", _pill("BLOCKED")],
                ],
            )
        ),
        "commercial": (
            _table(
                ["Business model", "Implication from this evidence", "Status"],
                [
                    [
                        "Standalone commercial product",
                        "Not supported by measured native-agent deltas; substitution risk remains open",
                        _pill("INCONCLUSIVE"),
                    ],
                    [
                        "Open-source product plus AI Product Engineering / FDE services",
                        "Evaluation harness and evidence packaging remain useful even if product delta is unproven",
                        _pill("INCONCLUSIVE"),
                    ],
                    [
                        "Internal accelerator for evaluation and agent implementation",
                        "Feasible as an internal eval layer; commercial moat is not demonstrated",
                        _pill("INCONCLUSIVE"),
                    ],
                ],
            )
            + "<p>No business model is recommended solely from feature availability.</p>"
            + "<h3>Architectural and commercial roadmap</h3>"
            + "<p>Import remaining ShopNova Tests, links, and attachments into SHN; "
            "enable Confluence or record it permanently unavailable; attach ShopNova "
            "sources to a Kernector project; restore native Rovo Chat or keep F1 blocked; "
            "dual-review Ground Truth before any commercial claim. Until then, Kernector "
            "should be positioned as an evaluation and project-context layer, not as a "
            "measured substitute for Claude Code, Cursor, Atlassian MCP, Rovo, or oasdiff.</p>"
        ),
        "limits": (
            _table(["Configuration or item", "Blocker", "Status"], blocker_rows)
            + f"<p>{html.escape(graphify_note)}</p>"
            + f"<p>{html.escape(oasdiff_note)}</p>"
            + f"<p>{html.escape(isolation_note)}</p>"
            + "<p>Ground Truth was not modified. Private corpus contents are not published. "
            "Corporate Jira was not queried. Cursor official docs redirected and were not "
            "used as product-capability evidence. Cursor cost remains NOT_MEASURABLE. "
            "F1 native Rovo Chat is BLOCKED. Dataset coverage is 550 live SHN issues versus "
            "589 canonical corpus objects.</p>"
        ),
        "repro": (
            "<p>Reproduce with:</p><pre>uv run python data/eval/spikes/734/scripts/"
            "run_t193u_native_agent_benchmark.py --stage all\n"
            "uv run python data/eval/spikes/734/scripts/generate_native_agent_report.py</pre>"
            "<p>Raw artifacts: runs/exploratory/t193u/</p>"
            f"<p>Canonical dashboard hash preserved: {_pill('VERIFIED' if canonical_ok else 'INCONCLUSIVE')} "
            f"{_esc(evidence.get('canonical_sha256'))}</p>"
            "<h3>Official documentation</h3>"
            f"<ul>{docs}</ul>"
            "<p>Claude Code model for native runs: claude-opus-5-6. Cursor native sessions "
            "recorded Claude Opus 5 300K High. Frozen #733 overlay "
            "LLM remains deepseek/deepseek-v4.1-flash. This is a different-model comparison. "
            f"Claude Code version: {_esc(claude.get('version'))}. Cursor Agent CLI version: "
            f"{_esc(cursor.get('version'))}. Graphify: {_esc((probe.get('graphify') or {}).get('version'))}. "
            f"oasdiff: {_esc((probe.get('oasdiff') or {}).get('version'))}.</p>"
        ),
    }
    body = []
    for sid, label in SECTIONS:
        body.append(
            f'<section id="{sid}"><h2>{html.escape(label)}</h2>{sections_html[sid]}</section>'
        )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>#733 native-agent comparative dashboard</title>
  <style>
    :root {{
      --ink: #1b1f24;
      --muted: #5b6470;
      --line: #d5dbe3;
      --paper: #f7f4ee;
      --card: #fff;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "Iowan Old Style", "Palatino Linotype", Palatino, serif;
      color: var(--ink);
      background: var(--paper);
      line-height: 1.45;
    }}
    header {{
      padding: 20px 24px 12px;
      border-bottom: 2px solid var(--ink);
      background: #efe8dc;
    }}
    h1 {{ margin: 0 0 8px; font-size: 1.55rem; overflow-wrap: break-word; }}
    h2 {{ margin: 0 0 10px; font-size: 1.25rem; }}
    h3 {{ margin: 16px 0 8px; font-size: 1.05rem; }}
    nav {{
      padding: 10px 24px;
      background: #fff;
      border-bottom: 1px solid var(--line);
    }}
    nav a {{
      display: inline-block;
      margin: 0 8px 6px 0;
      color: var(--ink);
      text-decoration: none;
      border: 1px solid var(--line);
      padding: 4px 8px;
      background: #fff;
    }}
    nav a:focus-visible, .skip:focus-visible, a:focus-visible {{
      outline: 2px solid var(--ink);
      outline-offset: 2px;
    }}
    nav a:hover, nav a:focus-visible, a:focus-visible {{
      outline: 2px solid var(--ink);
      outline-offset: 2px;
      background: #efe8dc;
    }}
    .skip {{
      position: absolute;
      left: -9999px;
    }}
    .skip:focus {{
      left: 12px;
      top: 12px;
      z-index: 2;
      background: #fff;
      padding: 8px;
    }}
    main {{ padding: 16px 24px 48px; max-width: 1400px; }}
    section {{
      background: var(--card);
      border: 1px solid var(--line);
      padding: 16px;
      margin: 0 0 16px;
      scroll-margin-top: 12px;
    }}
    .table-wrap {{ overflow-x: auto; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      margin: 8px 0 12px;
      font-size: 0.88rem;
      font-variant-numeric: tabular-nums;
    }}
    th, td {{
      border: 1px solid var(--line);
      padding: 6px 8px;
      vertical-align: top;
      text-align: left;
      overflow-wrap: break-word;
    }}
    th {{ background: #efe8dc; white-space: nowrap; }}
    td.nowrap, th.nowrap {{ white-space: nowrap; }}
    .banner {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 8px 0; }}
    .pill {{
      border: 1px solid var(--ink);
      padding: 2px 8px;
      font-size: 12px;
      background: #fff;
      display: inline-block;
      white-space: nowrap;
      overflow-wrap: normal;
    }}
    .pill.exploratory {{ background: #f3e2b3; }}
    .pill.blocked {{ background: #efd0d0; }}
    .pill.verified {{ background: #d7eadc; }}
    .pill.estimated {{ background: #d9e4f2; }}
    .pill.nottested {{ background: #ececec; }}
    .pill.inconclusive {{ background: #f3e2b3; }}
    .pill.incomplete {{ background: #f6e0c8; }}
    pre {{
      overflow: auto;
      background: #f4f1ea;
      padding: 8px;
      border: 1px solid var(--line);
    }}
    noscript {{
      display: block;
      margin: 8px 24px;
      padding: 8px;
      border: 1px solid var(--ink);
      background: #fff;
    }}
    p, li {{ max-width: 90ch; }}
  </style>
</head>
<body>
  <a class="skip" href="#exec">Skip to executive summary</a>
  <header>
    <h1>#733 native-agent comparative dashboard</h1>
    <div class="banner">
      <span class="pill inconclusive">Acceptance INCONCLUSIVE</span>
      <span class="pill {_status_class(differentiation)}">Differentiation {_esc(differentiation)}</span>
      <span class="pill exploratory">Grade EXPLORATORY</span>
      <span class="pill">Preserved comparative_dashboard.html</span>
    </div>
    <p>Native Claude Code and Cursor competitive benchmark. Results are diagnostic.
    Ground Truth remains draft. Canonical #733 dashboard is preserved.</p>
  </header>
  <noscript>This report renders configuration tables, scores, and blockers without JavaScript.</noscript>
  <nav aria-label="Report sections">{nav}</nav>
  <main>
    {"".join(body)}
  </main>
</body>
</html>
"""


def generate() -> Path:
    """Write the native-agent dashboard without modifying the canonical report.

    Returns:
        Path: Written HTML path.

    Raises:
        SystemExit: If the canonical dashboard hash changed.
    """
    if CANONICAL.is_file() and _sha256(CANONICAL) != CANONICAL_SHA256:
        raise SystemExit(
            "canonical comparative_dashboard.html hash changed; refusing to continue"
        )
    evidence = load_evidence()
    html_text = render_html(evidence)
    if "/Users/" in html_text:
        raise SystemExit("native-agent dashboard leaked a local user path")
    OUT.write_text(html_text if html_text.endswith("\n") else html_text + "\n", encoding="utf-8")
    return OUT


def main() -> int:
    """CLI entry point.

    Returns:
        int: Process exit code.
    """
    path = generate()
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
