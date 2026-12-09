#!/usr/bin/env python3
"""IDE-agnostic scripted PoC for client-mediated MCP capability catalog (#649).

Demonstrates:
1. Loading Jira DC + Azure DevOps fixtures into ExternalCapabilityCatalog
2. Verification harness on both tools (partial support, no redesign)
3. Trust gate + handoff issue/consume + client_reported vs created semantics

Does not call Cursor/Claude APIs. Optional live probes: set
KERNECTOR_649_LIVE_PROBE=1 and provide sanitized tools/list JSON via
KERNECTOR_649_LIVE_TOOLS_JSON (never paste credentials).
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# Allow running as `python docs/spikes/.../poc/run_poc.py` from repo root.
_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from spikes.external_mcp_649.catalog import ExternalCapabilityCatalog
from spikes.external_mcp_649.fixture_loader import load_fixture
from spikes.external_mcp_649.handoff import HandoffStore, payload_hash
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
        server_version=fixture.get("server_version"),
        protocol_version=fixture.get("protocol_version"),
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
    catalog = ExternalCapabilityCatalog()
    _register(catalog, "jira_dc_tools_list.json")
    _register(catalog, "jira_cloud_tools_list.json")
    _register(catalog, "ado_tfs_tools_list.json")

    for key in catalog.list_keys():
        harness = run_verification_harness(catalog, key)
        print(f"harness[{key}] ok={harness.ok} failures={harness.failures}")
        _print_matrix(catalog, key)

    multi = assert_second_tool_onboarding(catalog, "jira_dc_mcp", "ado_tfs_mcp_fixture")
    print(f"\nsecond_tool_onboarding ok={multi.ok} failures={multi.failures}")

    create = catalog.evidence_for("jira_cloud_mcp", "create_work_item")
    decision = evaluate_trust(
        metadata_provenance="client_supplied",
        metadata_complete=True,
        create_evidence=create,
    )
    print(f"\ntrust draft_ok={decision.draft_ok} handoff_ok={decision.handoff_ok} reasons={decision.reasons}")

    store = HandoffStore()
    now = datetime.now(timezone.utc)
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
        destination="jira_cloud:DEMO:Story",
        now=now,
    )
    store.consume(
        handoff.handoff_id,
        workspace_id="ws-spike",
        user_id="user-spike",
        approved_payload_hash=digest,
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
                server_version=live.get("server_version"),
            )
            print(f"live inventory registered for {live['tool_key']} (sanitized).")
    else:
        print("\nLive probes skipped (set KERNECTOR_649_LIVE_PROBE=1 to enable).")

    print("\nPoC completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
