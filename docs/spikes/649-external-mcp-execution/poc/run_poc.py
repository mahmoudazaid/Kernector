#!/usr/bin/env python3
"""IDE-agnostic scripted PoC for client-mediated MCP capability catalog (#649).

Demonstrates:
1. Loading Jira DC + Cloud + Azure DevOps fixtures into ExternalCapabilityCatalog
2. Verification harness on all tools (partial support, no redesign)
3. Production trust gate blocks schema_supported create handoff
4. Simulated probe bundles never stamp runtime_verified
5. Fixture observation bundles (non-live) exercise first-use probe evaluation
6. After an accepted probe stamp, production handoff + client_reported semantics

Does not call Cursor/Claude APIs. Fixture observations are NOT live runtime
verification — see verification-procedure.md. Optional live inventory:
KERNECTOR_649_LIVE_PROBE=1 + KERNECTOR_649_LIVE_TOOLS_JSON.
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
from spikes.external_mcp_649.first_use_probe import (
    ProbeObservationBundle,
    ProbeStepObservation,
    authorize_capability_probe,
    evaluate_probe_bundle,
    reject_false_runtime_claim,
)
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


def _fixture_observation_bundle(
    create_tool: str,
    *,
    simulated: bool,
) -> ProbeObservationBundle:
    """Offline fixture bundle for evaluator demos — not a live MCP transcript."""
    return ProbeObservationBundle(
        probe_id="poc-fixture-probe",
        tool_key="jira_cloud_mcp",
        operation="create_work_item",
        workspace_id="ws-spike",
        project_ref="DEMO",
        destination="jira_cloud:DEMO:Story",
        client_identity="reference-scripted-poc",
        approved_by_user_id="user-spike",
        isolation_confirmed=True,
        steps=(
            ProbeStepObservation(
                tool_name=create_tool,
                sanitized_arguments={"projectKey": "DEMO", "summary": "poc probe"},
                sanitized_result={"key": "DEMO-1", "id": "1"},
                ok=True,
            ),
            ProbeStepObservation(
                tool_name="searchJiraIssuesUsingJql",
                sanitized_arguments={"jql": "key = DEMO-1"},
                sanitized_result={"issues": [{"key": "DEMO-1"}]},
                ok=True,
            ),
        ),
        evidence_kind="observed_mcp_transcript",
        claimed_identifier="DEMO-1",
        simulated=simulated,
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
        f"\ntrust(schema/production) draft_ok={schema_decision.draft_ok} "
        f"handoff_ok={schema_decision.handoff_ok} reasons={schema_decision.reasons}"
    )
    if schema_decision.handoff_ok:
        failures.append("schema_supported_create_must_block_handoff")

    assert create is not None
    assert create.tool_identity is not None

    probe_auth = authorize_capability_probe(
        operation="create_work_item",
        evidence=create,
        isolation_confirmed=True,
        human_approved=True,
        project_ref="DEMO",
    )
    print(
        f"capability_probe_auth handoff_ok={probe_auth.handoff_ok} "
        f"reasons={probe_auth.reasons}"
    )
    if not probe_auth.handoff_ok:
        failures.append("schema_supported_should_authorize_capability_probe")

    simulated = evaluate_probe_bundle(
        _fixture_observation_bundle(create.tool_identity, simulated=True),
        baseline=create,
    )
    print(f"simulated_probe accepted={simulated.accepted} reasons={simulated.reasons}")
    if simulated.accepted or simulated.updated_evidence is not None:
        failures.append("simulated_probe_must_not_stamp_runtime_verified")

    false_claim = reject_false_runtime_claim(
        claimed_status="runtime_verified",
        evidence=create,
        via_probe=False,
    )
    print(f"false_runtime_claim accepted={false_claim.accepted} reasons={false_claim.reasons}")
    if false_claim.accepted:
        failures.append("false_runtime_claim_must_be_rejected")

    # Fixture observation (simulated=False) exercises the evaluator path only.
    # Matrices must still say create is not live-verified in this environment.
    print(
        "\nNOTE: fixture observation below is offline PoC data, "
        "not live MCP runtime verification."
    )
    fixture_eval = evaluate_probe_bundle(
        _fixture_observation_bundle(create.tool_identity, simulated=False),
        baseline=create,
    )
    print(
        f"fixture_observation_probe accepted={fixture_eval.accepted} "
        f"reasons={fixture_eval.reasons}"
    )
    if not fixture_eval.accepted or fixture_eval.updated_evidence is None:
        failures.append("fixture_observation_probe_should_stamp_for_poc_path")
        verified = create
    else:
        verified = fixture_eval.updated_evidence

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
        f"trust(runtime/production) draft_ok={runtime_decision.draft_ok} "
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
            execution_mode="client_mediated",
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
        print(
            "\nLive probes skipped (set KERNECTOR_649_LIVE_PROBE=1 to enable). "
            "Fixture observations above are not live runtime verification."
        )

    if failures:
        print("\nPoC failed:")
        for item in failures:
            print(f"  - {item}")
        return 1

    print("\nPoC completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
