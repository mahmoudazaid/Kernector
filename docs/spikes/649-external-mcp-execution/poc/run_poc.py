#!/usr/bin/env python3
"""IDE-agnostic scripted PoC for client-mediated MCP capability catalog (#649).

Offline mode (default):
  Fixtures + harness + trust/probe evaluator demos. Fixture observations are
  NOT live runtime verification. Exit 0 only means offline PoC passed.

Live mode (KERNECTOR_649_LIVE_PROBE=1):
  Requires a real sanitized capture package (tools/list + tools/call) from an
  authorized MCP client/server — see verification-procedure.md and
  poc/capture_live_mcp.py. Missing prerequisites → LIVE_STATUS=BLOCKED, exit 2.
  Failed probe evaluation → LIVE_STATUS=FAIL, exit 1.
  Success → LIVE_STATUS=PASS, exit 0.

Does not call Cursor/Claude APIs. Does not store tracker credentials.
"""

from __future__ import annotations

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
from spikes.external_mcp_649.live_verification import (
    check_live_prerequisites,
    exit_code_for,
    live_probe_requested,
    load_live_capture,
    run_live_verification,
)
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


def _offline_fixture_bundle(
    create_tool: str,
    *,
    simulated: bool,
) -> ProbeObservationBundle:
    """Offline evaluator input — never counts as live runtime verification."""
    return ProbeObservationBundle(
        probe_id="poc-offline-fixture-probe",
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


def run_offline_poc() -> list[str]:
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
        _offline_fixture_bundle(create.tool_identity, simulated=True),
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

    print(
        "\nNOTE: offline fixture observation exercises the evaluator only; "
        "it is NOT live MCP runtime verification and must not update live matrices."
    )
    # Keep simulated=True for the offline "happy path" stamp demo so we never
    # confuse fixture data with live stamps. Production-handoff-after-stamp is
    # still demonstrated by constructing a mark via evaluate with a clearly
    # labeled offline bundle that the evaluator accepts only when not simulated.
    # For offline PoC we accept evaluator success on non-simulated fixture data
    # as a unit of the *evaluator*, then immediately label overall live as
    # NOT_REQUESTED.
    fixture_eval = evaluate_probe_bundle(
        _offline_fixture_bundle(create.tool_identity, simulated=False),
        baseline=create,
    )
    print(
        f"offline_fixture_evaluator accepted={fixture_eval.accepted} "
        f"reasons={fixture_eval.reasons} "
        f"(evaluator-only; live_status remains NOT_REQUESTED)"
    )
    if not fixture_eval.accepted or fixture_eval.updated_evidence is None:
        failures.append("offline_fixture_evaluator_should_accept_for_unit_path")
        verified = create
    else:
        verified = fixture_eval.updated_evidence

    cloud = catalog.get("jira_cloud_mcp")
    assert cloud is not None
    # Do not persist offline stamps into any live evidence store; in-memory only.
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
        f"trust(runtime/production demo) draft_ok={runtime_decision.draft_ok} "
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

    return failures


def run_live_section() -> tuple[str, list[str]]:
    """Returns (LIVE_STATUS, reason lines)."""
    prereq = check_live_prerequisites()
    if prereq.status == "NOT_REQUESTED":
        print("\nLIVE_STATUS=NOT_REQUESTED")
        return "NOT_REQUESTED", []
    if prereq.status == "BLOCKED":
        print("\nLIVE_STATUS=BLOCKED")
        for reason in prereq.reasons:
            print(f"  - {reason}")
        print(
            "See docs/spikes/649-external-mcp-execution/verification-procedure.md "
            "and poc/capture_live_mcp.py"
        )
        return "BLOCKED", list(prereq.reasons)

    assert prereq.capture_path is not None
    assert prereq.project_ref is not None
    assert prereq.approved_by is not None
    capture, load_errors = load_live_capture(prereq.capture_path)
    if capture is None:
        print("\nLIVE_STATUS=BLOCKED")
        for reason in load_errors:
            print(f"  - {reason}")
        return "BLOCKED", list(load_errors)

    catalog = ExternalCapabilityCatalog()
    result = run_live_verification(
        catalog,
        capture=capture,
        project_ref=prereq.project_ref,
        approved_by=prereq.approved_by,
    )
    print(f"\nLIVE_STATUS={result.status}")
    for reason in result.reasons:
        print(f"  - {reason}")
    print(
        f"live tool_key={result.tool_key} create_status={result.create_status} "
        f"identifier={result.claimed_identifier} "
        f"metadata_ops={result.metadata_ops_checked}"
    )
    if result.status != "PASS":
        return result.status, list(result.reasons)
    return "PASS", []


def main() -> int:
    offline_failures = run_offline_poc()
    if offline_failures:
        print("\nOffline PoC failed:")
        for item in offline_failures:
            print(f"  - {item}")

    live_status = "NOT_REQUESTED"
    live_reasons: list[str] = []
    if live_probe_requested():
        live_status, live_reasons = run_live_section()
    else:
        print(
            "\nLIVE_STATUS=NOT_REQUESTED "
            "(set KERNECTOR_649_LIVE_PROBE=1 to require live verification). "
            "Offline fixtures are not live runtime verification."
        )

    code = exit_code_for(live_status, offline_failures=bool(offline_failures))  # type: ignore[arg-type]
    if code == 0:
        if live_status == "PASS":
            print("\nPoC completed: offline OK + LIVE_STATUS=PASS")
        else:
            print("\nPoC completed: offline OK (live not requested)")
    elif live_status == "BLOCKED":
        print("\nPoC stopped: LIVE_STATUS=BLOCKED (exit 2)")
        for item in live_reasons:
            print(f"  - {item}")
    else:
        print("\nPoC failed.")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
