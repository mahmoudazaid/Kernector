"""Capability catalog and verification harness seams (#649)."""

from __future__ import annotations

from spikes.external_mcp_649.catalog import ExternalCapabilityCatalog
from spikes.external_mcp_649.fixture_loader import load_fixture
from spikes.external_mcp_649.inventory import mark_probe_failure, mark_runtime_verified
from spikes.external_mcp_649.verification import (
    assert_second_tool_onboarding,
    run_verification_harness,
)


def _register(catalog: ExternalCapabilityCatalog, name: str, **overrides):
    fixture = load_fixture(name)
    return catalog.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture.get("explicit_mappings", {}),
        declared_unsupported=fixture.get("declared_unsupported"),
        declared_untested=fixture.get("declared_untested"),
        server_version=fixture.get("server_version"),
        protocol_version=fixture.get("protocol_version"),
        client_identity=fixture.get("client_identity"),
        client_version=fixture.get("client_version"),
        **overrides,
    )


def test_partial_support_accepted_for_jira_dc() -> None:
    catalog = ExternalCapabilityCatalog()
    descriptor = _register(catalog, "jira_dc_tools_list.json")
    result = run_verification_harness(catalog, descriptor.tool_key)
    assert result.ok, result.failures
    create = catalog.evidence_for("jira_dc_mcp", "create_work_item")
    meta = catalog.evidence_for("jira_dc_mcp", "discover_create_fields")
    assert create is not None and create.verification_status == "schema_supported"
    assert create.tool_identity == "jira_createIssue"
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
    ado_transitions = catalog.evidence_for(
        "ado_tfs_mcp_fixture", "discover_transitions"
    )
    assert ado_transitions is not None
    assert ado_transitions.verification_status == "untested"


def test_fingerprint_change_marks_prior_runtime_stale() -> None:
    catalog = ExternalCapabilityCatalog()
    fixture = load_fixture("jira_cloud_tools_list.json")
    first = catalog.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_untested=fixture.get("declared_untested"),
        server_version=fixture.get("server_version"),
    )
    evidence = []
    for row in first.evidence:
        if row.operation == "create_work_item":
            evidence.append(mark_runtime_verified(row, project_ref="DEMO"))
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
        declared_untested=fixture.get("declared_untested"),
        server_version=fixture.get("server_version"),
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


def test_reregister_same_inventory_preserves_stale_and_auth_failed() -> None:
    catalog = ExternalCapabilityCatalog()
    fixture = load_fixture("jira_dc_tools_list.json")
    first = _register(catalog, "jira_dc_tools_list.json")
    evidence = []
    for row in first.evidence:
        if row.operation == "create_work_item":
            evidence.append(mark_runtime_verified(row))
        elif row.operation == "search_work_items":
            evidence.append(
                mark_probe_failure(row, status="auth_failed", reason="401")
            )
        else:
            evidence.append(row)
    catalog.replace_evidence(fixture["tool_key"], tuple(evidence))

    # Fingerprint change → stale create
    mutated = list(fixture["tools"]) + [{"name": "noise", "description": "x"}]
    catalog.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=mutated,
        explicit_mappings=fixture["explicit_mappings"],
        declared_unsupported=fixture.get("declared_unsupported"),
        server_version=fixture.get("server_version"),
        client_identity=fixture.get("client_identity"),
        client_version=fixture.get("client_version"),
    )
    assert (
        catalog.evidence_for(fixture["tool_key"], "create_work_item").verification_status
        == "stale"
    )

    # Same mutated inventory again must keep stale / not reopen handoff.
    catalog.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=mutated,
        explicit_mappings=fixture["explicit_mappings"],
        declared_unsupported=fixture.get("declared_unsupported"),
        server_version=fixture.get("server_version"),
        client_identity=fixture.get("client_identity"),
        client_version=fixture.get("client_version"),
    )
    assert (
        catalog.evidence_for(fixture["tool_key"], "create_work_item").verification_status
        == "stale"
    )

    # Fresh register with original tools + auth_failed preserved when same fp/version
    fresh = _register(ExternalCapabilityCatalog(), "jira_dc_tools_list.json")
    catalog2 = ExternalCapabilityCatalog()
    catalog2.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_unsupported=fixture.get("declared_unsupported"),
        server_version=fixture.get("server_version"),
    )
    failed = []
    for row in catalog2.get(fixture["tool_key"]).evidence:
        if row.operation == "search_work_items":
            failed.append(mark_probe_failure(row, status="auth_failed", reason="401"))
        else:
            failed.append(row)
    catalog2.replace_evidence(fixture["tool_key"], tuple(failed))
    catalog2.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_unsupported=fixture.get("declared_unsupported"),
        server_version=fixture.get("server_version"),
    )
    search = catalog2.evidence_for(fixture["tool_key"], "search_work_items")
    assert search is not None
    assert search.verification_status == "auth_failed"
    assert search.failed_at is not None
    assert fresh.tool_key == "jira_dc_mcp"


def test_server_version_change_downgrades_runtime_verified() -> None:
    catalog = ExternalCapabilityCatalog()
    fixture = load_fixture("jira_dc_tools_list.json")
    first = catalog.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_unsupported=fixture.get("declared_unsupported"),
        server_version="0.43.2",
    )
    catalog.replace_evidence(
        fixture["tool_key"],
        tuple(
            mark_runtime_verified(row) if row.operation == "create_work_item" else row
            for row in first.evidence
        ),
    )
    catalog.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_unsupported=fixture.get("declared_unsupported"),
        server_version="0.44.0",
    )
    create = catalog.evidence_for(fixture["tool_key"], "create_work_item")
    assert create is not None
    assert create.verification_status == "stale"


def test_explicit_mapping_outside_inventory_fails_closed() -> None:
    catalog = ExternalCapabilityCatalog()
    fixture = load_fixture("jira_dc_tools_list.json")
    catalog.register_from_inventory(
        tool_key=fixture["tool_key"],
        server_identity=fixture["server_identity"],
        discovered_tools=fixture["tools"],
        explicit_mappings={"create_work_item": "no_such_tool"},
        declared_unsupported=fixture.get("declared_unsupported"),
        server_version=fixture.get("server_version"),
    )
    create = catalog.evidence_for(fixture["tool_key"], "create_work_item")
    assert create is not None
    assert create.verification_status == "unmapped"
    assert create.tool_identity is None
    harness = run_verification_harness(catalog, fixture["tool_key"])
    assert harness.ok, harness.failures
