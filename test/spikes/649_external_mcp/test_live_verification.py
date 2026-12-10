"""Live verification prerequisites and capture rules (#649)."""

from __future__ import annotations

import json
from pathlib import Path

from spikes.external_mcp_649.catalog import ExternalCapabilityCatalog
from spikes.external_mcp_649.live_verification import (
    check_live_prerequisites,
    exit_code_for,
    live_probe_requested,
    load_live_capture,
    run_live_verification,
)


def _valid_capture(*, live: bool = True) -> dict:
    return {
        "live": live,
        "source": "stdio_mcp_capture",
        "tool_key": "live_jira_mcp",
        "server_identity": "authorized-jira-mcp",
        "client_identity": "reference-stdio-capture",
        "operation": "create_work_item",
        "evidence_kind": "observed_mcp_transcript",
        "claimed_identifier": "PROBE-1",
        "tools_list": [
            {
                "name": "createJiraIssue",
                "description": "create",
                "inputSchema": {"type": "object"},
            },
            {
                "name": "searchJiraIssuesUsingJql",
                "description": "search",
                "inputSchema": {"type": "object"},
            },
        ],
        "explicit_mappings": {
            "create_work_item": "createJiraIssue",
            "search_work_items": "searchJiraIssuesUsingJql",
        },
        "calls": [
            {
                "tool": "createJiraIssue",
                "arguments": {"projectKey": "PROBE", "summary": "live"},
                "result": {"key": "PROBE-1"},
                "ok": True,
            },
            {
                "tool": "searchJiraIssuesUsingJql",
                "arguments": {"jql": "key = PROBE-1"},
                "result": {"issues": [{"key": "PROBE-1"}]},
                "ok": True,
            },
        ],
    }


def test_live_not_requested_by_default() -> None:
    assert live_probe_requested({}) is False
    result = check_live_prerequisites({})
    assert result.status == "NOT_REQUESTED"
    assert exit_code_for("NOT_REQUESTED", offline_failures=False) == 0


def test_live_requested_without_capture_is_blocked() -> None:
    env = {"KERNECTOR_649_LIVE_PROBE": "1"}
    result = check_live_prerequisites(env)
    assert result.status == "BLOCKED"
    assert any("LIVE_CAPTURE_JSON" in reason for reason in result.reasons)
    assert exit_code_for("BLOCKED", offline_failures=False) == 2


def test_tools_only_env_is_blocked_as_insufficient() -> None:
    env = {
        "KERNECTOR_649_LIVE_PROBE": "1",
        "KERNECTOR_649_LIVE_TOOLS_JSON": "/tmp/tools.json",
        "KERNECTOR_649_LIVE_PROJECT_REF": "PROBE",
        "KERNECTOR_649_LIVE_APPROVED_BY": "tester",
        "KERNECTOR_649_LIVE_ISOLATION_CONFIRMED": "1",
    }
    result = check_live_prerequisites(env)
    assert result.status == "BLOCKED"
    assert any("tools_list_only_insufficient" in reason for reason in result.reasons)


def test_fixture_path_rejected_as_live(tmp_path: Path) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    path = fixtures / "jira_cloud_tools_list.json"
    path.write_text(json.dumps(_valid_capture()), encoding="utf-8")
    env = {
        "KERNECTOR_649_LIVE_PROBE": "1",
        "KERNECTOR_649_LIVE_CAPTURE_JSON": str(path),
        "KERNECTOR_649_LIVE_PROJECT_REF": "PROBE",
        "KERNECTOR_649_LIVE_APPROVED_BY": "tester",
        "KERNECTOR_649_LIVE_ISOLATION_CONFIRMED": "1",
    }
    result = check_live_prerequisites(env)
    assert result.status == "BLOCKED"
    assert "capture_path_under_fixtures_not_live" in result.reasons


def test_example_capture_path_rejected(tmp_path: Path) -> None:
    path = tmp_path / "live-capture.example.json"
    path.write_text(json.dumps(_valid_capture()), encoding="utf-8")
    env = {
        "KERNECTOR_649_LIVE_PROBE": "1",
        "KERNECTOR_649_LIVE_CAPTURE_JSON": str(path),
        "KERNECTOR_649_LIVE_PROJECT_REF": "PROBE",
        "KERNECTOR_649_LIVE_APPROVED_BY": "tester",
        "KERNECTOR_649_LIVE_ISOLATION_CONFIRMED": "1",
    }
    result = check_live_prerequisites(env)
    assert result.status == "BLOCKED"
    assert "example_capture_not_live" in result.reasons


def test_load_rejects_non_live_and_empty_calls(tmp_path: Path) -> None:
    path = tmp_path / "capture.json"
    bad = _valid_capture(live=False)
    path.write_text(json.dumps(bad), encoding="utf-8")
    data, errors = load_live_capture(path)
    assert data is None
    assert "capture_missing_live_true" in errors

    bad2 = _valid_capture()
    bad2["calls"] = []
    path.write_text(json.dumps(bad2), encoding="utf-8")
    data, errors = load_live_capture(path)
    assert data is None
    assert "capture_calls_empty_not_live_verification" in errors


def test_live_capture_can_stamp_runtime_verified(tmp_path: Path) -> None:
    path = tmp_path / "live_capture.json"
    path.write_text(json.dumps(_valid_capture()), encoding="utf-8")
    capture, errors = load_live_capture(path)
    assert errors == ()
    assert capture is not None
    catalog = ExternalCapabilityCatalog()
    result = run_live_verification(
        catalog,
        capture=capture,
        project_ref="PROBE",
        approved_by="tester",
    )
    assert result.status == "PASS"
    assert result.create_status == "runtime_verified"
    evidence = catalog.evidence_for("live_jira_mcp", "create_work_item")
    assert evidence is not None
    assert evidence.verification_status == "runtime_verified"


def test_exit_codes() -> None:
    assert exit_code_for("PASS", offline_failures=False) == 0
    assert exit_code_for("NOT_REQUESTED", offline_failures=False) == 0
    assert exit_code_for("BLOCKED", offline_failures=False) == 2
    assert exit_code_for("FAIL", offline_failures=False) == 1
    assert exit_code_for("PASS", offline_failures=True) == 1
