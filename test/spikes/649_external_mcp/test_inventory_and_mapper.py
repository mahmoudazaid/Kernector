"""Inventory classifier and auto/explicit mapper seams (#649)."""

from __future__ import annotations

import pytest

from spikes.external_mcp_649.fixture_loader import load_fixture
from spikes.external_mcp_649.inventory import classify_inventory, mark_runtime_verified
from spikes.external_mcp_649.mapper import auto_map_candidates, resolve_mapping


def test_auto_map_candidates_from_tool_names() -> None:
    tools = [
        {"name": "jira_createIssue", "description": "Create issue"},
        {"name": "jira_searchIssues", "description": "JQL search"},
    ]
    candidates = auto_map_candidates(tools)
    assert candidates["create_work_item"] == "jira_createIssue"
    assert candidates["search_work_items"] == "jira_searchIssues"


def test_write_ops_require_explicit_mapping_and_inventory_membership() -> None:
    tool, kind = resolve_mapping(
        operation="create_work_item",
        explicit={},
        automatic={"create_work_item": "jira_createIssue"},
        discovered_names={"jira_createIssue"},
    )
    assert tool is None
    assert kind == "unmapped"

    tool, kind = resolve_mapping(
        operation="create_work_item",
        explicit={"create_work_item": "no_such_tool"},
        automatic={},
        discovered_names={"jira_createIssue"},
    )
    assert tool is None
    assert kind == "unmapped"

    tool, kind = resolve_mapping(
        operation="create_work_item",
        explicit={"create_work_item": "jira_createIssue"},
        automatic={"create_work_item": "other"},
        discovered_names={"jira_createIssue"},
    )
    assert tool == "jira_createIssue"
    assert kind == "explicit"


def test_auto_mapping_never_becomes_schema_supported() -> None:
    tools = [{"name": "jira_searchIssues", "description": "Search"}]
    _sanitized, _auto, evidence, _fp = classify_inventory(
        discovered_tools=tools,
        explicit_mappings={},
    )
    search = next(row for row in evidence if row.operation == "search_work_items")
    assert search.mapping_kind == "automatic"
    assert search.evidence_tier == "declared"
    assert search.verification_status == "untested"


def test_classify_dc_fixture_marks_unsupported_create_meta() -> None:
    fixture = load_fixture("jira_dc_tools_list.json")
    _sanitized, _auto, evidence, fingerprint = classify_inventory(
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_unsupported=fixture["declared_unsupported"],
        server_version=fixture["server_version"],
        client_identity=fixture.get("client_identity"),
        client_version=fixture.get("client_version"),
    )
    assert fingerprint
    by_op = {row.operation: row for row in evidence}
    assert by_op["discover_create_fields"].verification_status == "unsupported"
    assert by_op["create_work_item"].mapping_kind == "explicit"
    assert by_op["create_work_item"].verification_status == "schema_supported"
    assert by_op["create_work_item"].tool_identity == "jira_createIssue"
    assert by_op["discover_link_types"].verification_status == "schema_supported"
    assert by_op["discover_link_types"].tool_identity == "jira_getIssueLinkTypes"


def test_ado_and_cloud_use_untested_not_unsupported_for_uninspected() -> None:
    ado = load_fixture("ado_tfs_tools_list.json")
    _s, _a, evidence, _fp = classify_inventory(
        discovered_tools=ado["tools"],
        explicit_mappings=ado["explicit_mappings"],
        declared_untested=ado["declared_untested"],
    )
    by_op = {row.operation: row for row in evidence}
    assert by_op["discover_transitions"].verification_status == "untested"
    assert by_op["discover_transitions"].provenance == "mcp_tools_list"

    cloud = load_fixture("jira_cloud_tools_list.json")
    _s, _a, evidence, _fp = classify_inventory(
        discovered_tools=cloud["tools"],
        explicit_mappings=cloud["explicit_mappings"],
        declared_untested=cloud["declared_untested"],
    )
    by_op = {row.operation: row for row in evidence}
    assert by_op["discover_assignable_users"].tool_identity == (
        "listJiraIssueAssignableUsers"
    )
    assert by_op["discover_components"].tool_identity == "listJiraProjectComponents"
    assert by_op["discover_components"].verification_status == "schema_supported"
    assert by_op["discover_priorities"].verification_status == "untested"


def test_runtime_upgrade_rejects_unmapped_and_redacts_secrets() -> None:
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
    with pytest.raises(ValueError, match="runtime_verified_requires_mapped_tool"):
        mark_runtime_verified(create)
