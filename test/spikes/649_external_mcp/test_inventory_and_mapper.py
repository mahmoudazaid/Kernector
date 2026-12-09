"""Inventory classifier and auto/explicit mapper seams (#649)."""

from __future__ import annotations

from spikes.external_mcp_649.fixture_loader import load_fixture
from spikes.external_mcp_649.inventory import classify_inventory, mark_runtime_verified
from spikes.external_mcp_649.mapper import auto_map_candidates, resolve_mapping


def test_auto_map_candidates_from_tool_names() -> None:
    tools = [
        {"name": "jira_create_issue", "description": "Create issue"},
        {"name": "jira_search", "description": "JQL search"},
    ]
    candidates = auto_map_candidates(tools)
    assert candidates["create_work_item"] == "jira_create_issue"
    assert candidates["search_work_items"] == "jira_search"


def test_write_ops_require_explicit_mapping() -> None:
    tool, kind = resolve_mapping(
        operation="create_work_item",
        explicit={},
        automatic={"create_work_item": "jira_create_issue"},
    )
    assert tool is None
    assert kind == "unmapped"

    tool, kind = resolve_mapping(
        operation="create_work_item",
        explicit={"create_work_item": "jira_create_issue"},
        automatic={"create_work_item": "other"},
    )
    assert tool == "jira_create_issue"
    assert kind == "explicit"


def test_classify_dc_fixture_marks_unsupported_create_meta() -> None:
    fixture = load_fixture("jira_dc_tools_list.json")
    _sanitized, _auto, evidence, fingerprint = classify_inventory(
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_unsupported=fixture["declared_unsupported"],
        server_version=fixture["server_version"],
    )
    assert fingerprint
    by_op = {row.operation: row for row in evidence}
    assert by_op["discover_create_fields"].verification_status == "unsupported"
    assert by_op["create_work_item"].mapping_kind == "explicit"
    assert by_op["create_work_item"].verification_status == "schema_supported"
    assert by_op["discover_link_types"].verification_status == "schema_supported"


def test_runtime_upgrade_and_secret_redaction_on_classify() -> None:
    fixture = load_fixture("negative_malformed.json")
    sanitized, _auto, evidence, _fp = classify_inventory(
        discovered_tools=fixture["tools"],
        explicit_mappings={},
    )
    blob = str(sanitized).lower()
    assert "sk-live-should-redact" not in blob
    assert "secret-token-value" not in blob
    create = next(row for row in evidence if row.operation == "create_work_item")
    assert create.verification_status == "unmapped"
    upgraded = mark_runtime_verified(create)
    # Still should not claim verified without a tool identity in real flows;
    # helper upgrades the row for harness testing when probe succeeded on a mapped op.
    assert upgraded.verification_status == "runtime_verified"
