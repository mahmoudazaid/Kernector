#!/usr/bin/env python3
"""IDE-agnostic scripted PoC for client-mediated MCP capability catalog (#649).

Demonstrates:
1. Loading Jira DC + Azure DevOps fixtures into ExternalCapabilityCatalog
2. Verification harness on both tools (partial support, no redesign)
3. Trust gate blocks schema_supported create; handoff only after runtime_verified
4. client_reported vs created semantics

Does not call Cursor/Claude APIs. Optional live probes: set
KERNECTOR_649_LIVE_PROBE=1 and provide sanitized tools/list JSON via
KERNECTOR_649_LIVE_TOOLS_JSON (never paste credentials).
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Allow running as `python docs/spikes/.../poc/run_poc.py` from repo root.
_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from spikes.external_mcp_649.catalog import ExternalCapabilityCatalog
from spikes.external_mcp_649.fixture_loader import load_fixture
from spikes.external_mcp_649.handoff import HandoffStore, payload_hash
from spikes.external_mcp_649.inventory import mark_runtime_verified
from spikes.external_mcp_649.outcomes import (
    record_client_reported,
    record_handed_off,
)
from spikes.external_mcp_649.trust_gate import evaluate_trust
from spikes.external_mcp_649.verification import (
    assert_second_tool_onboarding,
    run_verification_harness,
)


def _register(catalog: ExternalCapabilityCatalog, fixture_name: str):
    fixture = load_fixture(fixture_name)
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
    )


def _print_matrix(catalog: ExternalCapabilityCatalog, tool_key: str) -> None:
    descriptor = catalog.get(tool_key)
    assert descriptor is not None
    print(f"\n=== {tool_key} ({descriptor.server_identity}@{descriptor.server_version}) ===")
    for row in descriptor.evidence:
        print(
            f"  {row.operation:40} {row.verification_status:18} "
            f"tier={row.evidence_tier:18} map={row.mapping_kind:10} "
            f"tool={row.tool_identity or '-'}"
        )


def main() -> int:
    failures: list[str] = []
    catalog = ExternalCapabilityCatalog()
    _register(catalog, "jira_dc_tools_list.json")
    _register(catalog, "jira_cloud_tools_list.json")
    _register(catalog, "ado_tfs_tools_list.json")

    for key in catalog.list_keys():
        harness = run_verification_harness(catalog, key)
        print(f"harness[{key}] ok={harness.ok} failures={harness.failures}")
        if not harness.ok:
            failures.append(f"harness:{key}:{','.join(harness.failures)}")
        _print_matrix(catalog, key)

    multi = assert_second_tool_onboarding(catalog, "jira_dc_mcp", "ado_tfs_mcp_fixture")
    print(f"\nsecond_tool_onboarding ok={multi.ok} failures={multi.failures}")
    if not multi.ok:
        failures.append(f"second_tool:{','.join(multi.failures)}")

    create = catalog.evidence_for("jira_cloud_mcp", "create_work_item")
    now = datetime.now(timezone.utc)
    schema_decision = evaluate_trust(
        metadata_provenance="client_supplied",
        metadata_complete=True,
        create_evidence=create,
        now=now,
    )
    print(
        f"\ntrust(schema) draft_ok={schema_decision.draft_ok} "
        f"handoff_ok={schema_decision.handoff_ok} reasons={schema_decision.reasons}"
    )
    if schema_decision.handoff_ok:
        failures.append("schema_supported_create_must_block_handoff")

    # Demonstrate handoff protocol only after a scoped runtime_verified stamp.
    assert create is not None
    verified = mark_runtime_verified(
        create,
        detail="poc_simulated_probe",
        workspace_id="ws-spike",
        project_ref="DEMO",
        destination="jira_cloud:DEMO:Story",
    )
    cloud = catalog.get("jira_cloud_mcp")
    assert cloud is not None
    catalog.replace_evidence(
        "jira_cloud_mcp",
        tuple(
            verified if row.operation == "create_work_item" else row
            for row in cloud.evidence
        ),
    )
    runtime_decision = evaluate_trust(
        metadata_provenance="client_supplied",
        metadata_complete=True,
        create_evidence=verified,
        expected_workspace_id="ws-spike",
        expected_project_ref="DEMO",
        expected_destination="jira_cloud:DEMO:Story",
        metadata_fetched_at=now,
        revalidation_due_at=now + timedelta(hours=1),
        now=now,
    )
    print(
        f"trust(runtime) draft_ok={runtime_decision.draft_ok} "
        f"handoff_ok={runtime_decision.handoff_ok} reasons={runtime_decision.reasons}"
    )
    if not runtime_decision.handoff_ok:
        failures.append("runtime_verified_create_should_allow_handoff")
    else:
        store = HandoffStore()
        digest = payload_hash('{"summary":"spike poc","project":"DEMO"}')
        handoff = store.issue(
            workspace_id="ws-spike",
            user_id="user-spike",
            project_ref="DEMO",
            approved_payload_hash=digest,
            metadata_snapshot_ref="snap-1",
            metadata_provenance="client_supplied",
            metadata_fetched_at=now,
            capability_tool_key="jira_cloud_mcp",
            capability_snapshot_hash=cloud.schema_fingerprint,
            destination="jira_cloud:DEMO:Story",
            now=now,
        )
        store.consume(
            handoff.handoff_id,
            workspace_id="ws-spike",
            user_id="user-spike",
            approved_payload_hash=digest,
            capability_snapshot_hash=cloud.schema_fingerprint,
            now=now,
        )
        handed = record_handed_off(handoff.handoff_id)
        reported = record_client_reported(
            handoff_id=handoff.handoff_id,
            claimed_identifier="DEMO-1",
            detail="external client claim only",
        )
        print(
            f"outcomes handed_off.verified={handed.is_verified_success} "
            f"client_reported.verified={reported.is_verified_success}"
        )
        if handed.is_verified_success or reported.is_verified_success:
            failures.append("client_outcomes_must_not_be_verified_success")

    if os.environ.get("KERNECTOR_649_LIVE_PROBE") == "1":
        live_path = os.environ.get("KERNECTOR_649_LIVE_TOOLS_JSON")
        if not live_path:
            print("LIVE probe requested but KERNECTOR_649_LIVE_TOOLS_JSON unset; skipping.")
        else:
            with open(live_path, encoding="utf-8") as handle:
                live = json.load(handle)
            catalog.register_from_inventory(
                tool_key=live["tool_key"],
                server_identity=live.get("server_identity", "live"),
                discovered_tools=live["tools"],
                explicit_mappings=live.get("explicit_mappings", {}),
                declared_unsupported=live.get("declared_unsupported"),
                declared_untested=live.get("declared_untested"),
                server_version=live.get("server_version"),
                client_identity=live.get("client_identity"),
                client_version=live.get("client_version"),
            )
            live_harness = run_verification_harness(catalog, live["tool_key"])
            print(
                f"live inventory registered for {live['tool_key']} "
                f"harness.ok={live_harness.ok}"
            )
            if not live_harness.ok:
                failures.append(f"live_harness:{','.join(live_harness.failures)}")
    else:
        print("\nLive probes skipped (set KERNECTOR_649_LIVE_PROBE=1 to enable).")

    if failures:
        print("\nPoC failed:")
        for item in failures:
            print(f"  - {item}")
        return 1

    print("\nPoC completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
