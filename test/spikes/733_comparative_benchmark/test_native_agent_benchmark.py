"""Native-agent #733 extension: configs, leakage, and standalone report."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPTS = REPO / "data" / "eval" / "spikes" / "734" / "scripts"
OUT = REPO / "data" / "eval" / "spikes" / "734" / "deliverables" / "733"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from run_t177u_native_graphify_eval import summarize_scores  # noqa: E402
from run_t193u_native_agent_benchmark import (  # noqa: E402
    CONFIGS,
    PREDECLARED_API_PAIRS,
    PREDECLARED_CODE_CASES,
    _cursor_dc_leak,
    agent_prompt,
    config_blockers,
)

HTML = OUT / "native_agent_comparative_dashboard.html"
CANONICAL = OUT / "comparative_dashboard.html"
CANONICAL_SHA256 = (
    "477226ceb87f4ba4e60cd6af2a31c40424819acbf4abf8a3b05f9afcbaeb0b2c"
)
SECTIONS = (
    "1. Executive Summary",
    "2. Benchmark Configurations",
    "3. Capability Comparison Matrix",
    "4. Dataset and Ground Truth Readiness",
    "5. Retrieval Performance",
    "6. Change Impact Analysis",
    "7. API Contract Analysis",
    "8. Answer Quality and Citation Grounding",
    "9. Token Usage, Latency and Cost",
    "10. Setup and Maintenance Effort",
    "11. Build vs. Buy Analysis",
    "12. Kernector Competitive Differentiation",
    "13. Commercial Viability and Substitution Risk",
    "14. Limitations and Blockers",
    "15. Reproducibility and Raw Evidence",
)


def test_native_configs_cover_n1_through_n6() -> None:
    assert tuple(CONFIGS) == ("N1", "N2", "N3", "N4", "N5", "N6")
    assert CONFIGS["N1"]["tools"] == ("Read", "Grep", "Glob")
    assert CONFIGS["N1"]["graphify"] is False
    assert CONFIGS["N3"]["graphify"] is True
    assert CONFIGS["N4"]["kernector_mcp"] is True
    assert CONFIGS["N6"]["agent"] == "Cursor"


def test_prompts_do_not_leak_ground_truth_markers() -> None:
    prompt = agent_prompt("N1", "Which files implement the cancelled SRE count?")
    lowered = prompt.lower()
    for marker in (
        "ground_truth",
        "expected_breaking",
        "expected_impacted",
        "prospective_impact_gold",
        "acceptance_grade",
    ):
        assert marker not in lowered
    assert PREDECLARED_CODE_CASES[0] == "PROS-001"
    assert "openai-a27cad2f-d9c3021a" in PREDECLARED_API_PAIRS


def test_cursor_dc_leak_ignores_prompt_prohibition() -> None:
    prompt = agent_prompt("N5", "Show the native source-document identifier.")
    assert "Do not use corporate Jira Data Center hosts." in prompt
    assert _cursor_dc_leak([], prompt) is False
    assert _cursor_dc_leak(
        [{"name": "jira-get_issue", "result_preview": "", "input": {}}],
        prompt,
    )
    assert _cursor_dc_leak(
        [],
        prompt + " host=portail.agir.orange.com",
    )


def test_summarize_scores_skips_unmeasured_cursor_cost() -> None:
    summary = summarize_scores(
        [
            {
                "split": "tuning",
                "total_cost_usd": None,
                "elapsed_ms": 1200,
                "num_turns": 3,
                "usage": {"input_tokens": 10, "output_tokens": 4},
                "false_positives": [],
            },
            {
                "split": "tuning",
                "total_cost_usd": "NOT_MEASURABLE",
                "elapsed_ms": 800,
                "num_turns": 2,
                "usage": {"input_tokens": 8, "output_tokens": 2},
                "false_positives": [],
            },
        ]
    )
    assert summary["tuning"]["mean_cost_usd"] is None
    assert summary["tuning"]["mean_latency_ms"] == 1000.0


def test_fail_closed_blockers_do_not_simulate_native_execution() -> None:
    probe = {
        "claude": {"installed": True, "logged_in": True},
        "cursor": {
            "installed": True,
            "logged_in": False,
            "api_key_set": False,
            "blocker": "Cursor Agent CLI is not logged in and CURSOR_API_KEY is unset",
        },
        "jira_mcp_claude_connected": False,
        "jira_mcp_cursor_connected": False,
        "kernector_mcp": {
            "blocker": "Kernector MCP is not listening on 127.0.0.1:8100"
        },
        "graphify": {"installed": True},
        "oasdiff": {"docker_image": "tufin/oasdiff:v1.44.0"},
        "blockers": {
            "n2_jira": "Claude Code has no connected Jira/Confluence MCP."
        },
    }
    assert config_blockers("N1", probe) == []
    assert any("Jira" in item for item in config_blockers("N2", probe))
    assert any("Kernector MCP" in item for item in config_blockers("N4", probe))
    n5 = config_blockers("N5", probe)
    assert any("Cursor Agent CLI" in item for item in n5)
    assert any("corporate host" in item for item in n5)


def test_native_report_is_standalone_and_preserves_canonical_dashboard() -> None:
    assert CANONICAL.is_file()
    digest = __import__("hashlib").sha256(CANONICAL.read_bytes()).hexdigest()
    assert digest == CANONICAL_SHA256
    html = HTML.read_text(encoding="utf-8")
    assert "<noscript>" in html
    assert "const DATA =" not in html
    assert "/Users/" not in html
    for section in SECTIONS:
        assert section in html
    for name in (
        "Claude Code native retrieval and file exploration",
        "Claude Code native retrieval + Jira/Confluence MCP + oasdiff",
        "Claude Code native retrieval + Graphify + Jira/Confluence MCP + oasdiff",
        "Claude Code native retrieval + Kernector MCP",
        "Cursor native retrieval + Jira/Confluence MCP + oasdiff",
        "Cursor native retrieval + Kernector MCP",
        "Atlassian Rovo / Teamwork Graph directly",
    ):
        assert name in html
    assert "Executed genuine native configurations: N1, N2, N3, N4, N5, N6" in html
    assert "Blocked configurations: F1" in html
    assert "MCP invocation versus discovery" in html
    for status in (
        "VERIFIED",
        "ESTIMATED",
        "NOT_TESTED",
        "BLOCKED",
        "INCONCLUSIVE",
        "INCOMPLETE",
        "NOT_MEASURABLE",
        "EXPLORATORY",
    ):
        assert status in html
    assert "Acceptance INCONCLUSIVE" in html
    assert "Differentiation INCONCLUSIVE" in html
    assert "Grade EXPLORATORY" in html
    assert 'href="https://code.claude.com/docs/en/how-claude-code-works"' in html
    assert 'href="https://code.claude.com/docs/en/mcp"' in html
    assert 'href="https://cursor.com/docs"' in html
    assert 'href="https://developer.atlassian.com/cloud/rovo-mcp/"' in html
    assert 'href="https://github.com/oasdiff/oasdiff"' in html
    assert "white-space: nowrap" in html
    assert "Graphify CLI invocations counted from traces" in html
    assert "oasdiff breaking" in html
    assert "N1 API isolation caveat" in html
    assert "cold / warm / repeat" in html
    summary = json.loads(
        (OUT / "runs" / "exploratory" / "t193u" / "execution_summary.json").read_text(
            encoding="utf-8"
        )
    )
    assert summary["differentiation"] in {
        "STRONG DIFFERENTIATION",
        "PARTIAL DIFFERENTIATION",
        "NO DEMONSTRATED DIFFERENTIATION",
        "INCONCLUSIVE",
    }
    assert summary["canonical_dashboard_preserved"] is True
