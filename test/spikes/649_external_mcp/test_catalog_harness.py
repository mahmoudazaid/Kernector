"""Capability catalog and verification harness seams (#649)."""

from __future__ import annotations

from spikes.external_mcp_649.catalog import ExternalCapabilityCatalog
from spikes.external_mcp_649.fixture_loader import load_fixture
from spikes.external_mcp_649.verification import (
    assert_second_tool_onboarding,
    run_verification_harness,
)


def _register(catalog: ExternalCapabilityCatalog, name: str):
    fixture = load_fixture(name)
    return catalog.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture.get("explicit_mappings", {}),
        declared_unsupported=fixture.get("declared_unsupported"),
        server_version=fixture.get("server_version"),
        protocol_version=fixture.get("protocol_version"),
        client_version=fixture.get("client_version"),
    )


def test_partial_support_accepted_for_jira_dc() -> None:
    catalog = ExternalCapabilityCatalog()
    descriptor = _register(catalog, "jira_dc_tools_list.json")
    result = run_verification_harness(catalog, descriptor.tool_key)
    assert result.ok, result.failures
    create = catalog.evidence_for("jira_dc_mcp", "create_work_item")
    meta = catalog.evidence_for("jira_dc_mcp", "discover_create_fields")
    assert create is not None and create.verification_status == "schema_supported"
    assert meta is not None and meta.verification_status == "unsupported"


def test_second_tool_onboarding_ado_without_redesign() -> None:
    catalog = ExternalCapabilityCatalog()
    _register(catalog, "jira_dc_tools_list.json")
    _register(catalog, "ado_tfs_tools_list.json")
    result = assert_second_tool_onboarding(
        catalog, "jira_dc_mcp", "ado_tfs_mcp_fixture"
    )
    assert result.ok, result.failures
    ado_create = catalog.evidence_for("ado_tfs_mcp_fixture", "create_work_item")
    assert ado_create is not None
    assert ado_create.tool_identity == "wit_create_work_item"


def test_fingerprint_change_marks_prior_runtime_stale() -> None:
    catalog = ExternalCapabilityCatalog()
    fixture = load_fixture("jira_cloud_tools_list.json")
    first = catalog.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_unsupported=fixture.get("declared_unsupported"),
    )
    # Simulate prior runtime verification on create.
    from spikes.external_mcp_649.inventory import mark_runtime_verified

    evidence = []
    for row in first.evidence:
        if row.operation == "create_work_item":
            evidence.append(mark_runtime_verified(row))
        else:
            evidence.append(row)
    catalog.replace_evidence(fixture["tool_key"], tuple(evidence))
    assert (
        catalog.evidence_for(fixture["tool_key"], "create_work_item").verification_status
        == "runtime_verified"
    )

    mutated_tools = list(fixture["tools"]) + [
        {"name": "extra_tool", "description": "forces fingerprint change"}
    ]
    second = catalog.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=mutated_tools,
        explicit_mappings=fixture["explicit_mappings"],
        declared_unsupported=fixture.get("declared_unsupported"),
    )
    assert second.schema_fingerprint != first.schema_fingerprint
    create = catalog.evidence_for(fixture["tool_key"], "create_work_item")
    assert create is not None
    assert create.verification_status == "stale"
    harness = run_verification_harness(
        catalog,
        fixture["tool_key"],
        previous_fingerprint=first.schema_fingerprint,
    )
    assert harness.ok, harness.failures
