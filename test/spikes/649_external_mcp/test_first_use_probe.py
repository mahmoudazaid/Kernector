"""First-use capability probe: bootstrap without circular runtime_verified."""

from __future__ import annotations

from spikes.external_mcp_649.first_use_probe import (
    ProbeObservationBundle,
    ProbeStepObservation,
    authorize_capability_probe,
    evaluate_probe_bundle,
    reject_false_runtime_claim,
)
from spikes.external_mcp_649.fixture_loader import load_fixture
from spikes.external_mcp_649.inventory import classify_inventory, mark_stale
from spikes.external_mcp_649.models import CapabilityEvidence


def _create_baseline() -> CapabilityEvidence:
    fixture = load_fixture("jira_cloud_tools_list.json")
    _s, _a, evidence, _fp = classify_inventory(
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_untested=fixture.get("declared_untested"),
        client_identity=fixture.get("client_identity"),
        client_version=fixture.get("client_version"),
        workspace_id="ws-1",
        project_ref="PROBE",
        destination="jira:PROBE:Story",
    )
    return next(row for row in evidence if row.operation == "create_work_item")


def _bundle(
    *,
    evidence_kind: str = "observed_mcp_transcript",
    simulated: bool = False,
    isolation: bool = True,
    steps: tuple[ProbeStepObservation, ...] | None = None,
    claimed: str | None = "PROBE-9",
    attestation: str | None = None,
) -> ProbeObservationBundle:
    baseline = _create_baseline()
    assert baseline.tool_identity is not None
    if steps is None:
        steps = (
            ProbeStepObservation(
                tool_name=baseline.tool_identity,
                sanitized_arguments={"projectKey": "PROBE", "summary": "probe"},
                sanitized_result={"key": "PROBE-9", "id": "10009"},
                ok=True,
            ),
            ProbeStepObservation(
                tool_name="searchJiraIssuesUsingJql",
                sanitized_arguments={"jql": "key = PROBE-9"},
                sanitized_result={"issues": [{"key": "PROBE-9"}]},
                ok=True,
            ),
        )
    return ProbeObservationBundle(
        probe_id="probe-1",
        tool_key="jira_cloud_mcp",
        operation="create_work_item",
        workspace_id="ws-1",
        project_ref="PROBE",
        destination="jira:PROBE:Story",
        client_identity="reference-scripted-poc",
        approved_by_user_id="user-1",
        isolation_confirmed=isolation,
        steps=steps,
        evidence_kind=evidence_kind,  # type: ignore[arg-type]
        claimed_identifier=claimed,
        simulated=simulated,
        operator_attestation_note=attestation,
    )


def test_first_use_probe_authorized_without_prior_runtime_verified() -> None:
    baseline = _create_baseline()
    assert baseline.verification_status == "schema_supported"
    decision = authorize_capability_probe(
        operation="create_work_item",
        evidence=baseline,
        isolation_confirmed=True,
        human_approved=True,
        project_ref="PROBE",
    )
    assert decision.handoff_ok is True
    assert "capability_probe_authorized" in decision.reasons


def test_probe_blocked_without_hitl_or_isolation() -> None:
    baseline = _create_baseline()
    assert (
        authorize_capability_probe(
            operation="create_work_item",
            evidence=baseline,
            isolation_confirmed=True,
            human_approved=False,
            project_ref="PROBE",
        ).handoff_ok
        is False
    )
    assert (
        authorize_capability_probe(
            operation="create_work_item",
            evidence=baseline,
            isolation_confirmed=False,
            human_approved=True,
            project_ref="PROBE",
        ).handoff_ok
        is False
    )


def test_successful_transcript_probe_stamps_runtime_verified() -> None:
    baseline = _create_baseline()
    result = evaluate_probe_bundle(_bundle(), baseline=baseline)
    assert result.accepted is True
    assert result.updated_evidence is not None
    assert result.updated_evidence.verification_status == "runtime_verified"


def test_simulated_probe_never_stamps() -> None:
    baseline = _create_baseline()
    result = evaluate_probe_bundle(_bundle(simulated=True), baseline=baseline)
    assert result.accepted is False
    assert "simulated_probe_cannot_stamp_runtime_verified" in result.reasons
    assert result.updated_evidence is None


def test_untrusted_client_claim_never_stamps() -> None:
    baseline = _create_baseline()
    result = evaluate_probe_bundle(
        _bundle(evidence_kind="untrusted_client_claim"),
        baseline=baseline,
    )
    assert result.accepted is False
    assert "untrusted_client_claim_insufficient" in result.reasons


def test_blocked_probe_records_failure_status() -> None:
    baseline = _create_baseline()
    assert baseline.tool_identity is not None
    steps = (
        ProbeStepObservation(
            tool_name=baseline.tool_identity,
            sanitized_arguments={"projectKey": "PROBE"},
            sanitized_result=None,
            ok=False,
            error_class="rate_limited",
        ),
    )
    result = evaluate_probe_bundle(_bundle(steps=steps), baseline=baseline)
    assert result.accepted is False
    assert result.updated_evidence is not None
    assert result.updated_evidence.verification_status == "rate_limited"


def test_write_probe_without_follow_up_read_blocked() -> None:
    baseline = _create_baseline()
    assert baseline.tool_identity is not None
    steps = (
        ProbeStepObservation(
            tool_name=baseline.tool_identity,
            sanitized_arguments={"projectKey": "PROBE"},
            sanitized_result={"key": "PROBE-9"},
            ok=True,
        ),
    )
    result = evaluate_probe_bundle(_bundle(steps=steps), baseline=baseline)
    assert result.accepted is False
    assert "write_probe_requires_follow_up_read_or_attestation" in result.reasons


def test_operator_attestation_can_stamp() -> None:
    baseline = _create_baseline()
    assert baseline.tool_identity is not None
    steps = (
        ProbeStepObservation(
            tool_name=baseline.tool_identity,
            sanitized_arguments={"projectKey": "PROBE"},
            sanitized_result={"key": "PROBE-9"},
            ok=True,
        ),
    )
    result = evaluate_probe_bundle(
        _bundle(
            evidence_kind="operator_attested",
            steps=steps,
            attestation="Confirmed PROBE-9 in Jira UI",
        ),
        baseline=baseline,
    )
    assert result.accepted is True
    assert result.updated_evidence is not None
    assert result.updated_evidence.verification_status == "runtime_verified"


def test_false_runtime_claim_rejected() -> None:
    baseline = _create_baseline()
    result = reject_false_runtime_claim(
        claimed_status="runtime_verified",
        evidence=baseline,
        via_probe=False,
    )
    assert result.accepted is False
    assert "false_runtime_verified_claim" in result.reasons


def test_stale_capability_allows_revalidation_probe() -> None:
    baseline = mark_stale(_create_baseline(), reason="fingerprint_changed")
    decision = authorize_capability_probe(
        operation="create_work_item",
        evidence=baseline,
        isolation_confirmed=True,
        human_approved=True,
        project_ref="PROBE",
    )
    assert decision.handoff_ok is True
    result = evaluate_probe_bundle(_bundle(), baseline=baseline)
    assert result.accepted is True
    assert result.updated_evidence is not None
    assert result.updated_evidence.verification_status == "runtime_verified"


def test_additional_tool_create_probe_path() -> None:
    """ADO fixture create op can enter probe auth without prior runtime stamp."""
    fixture = load_fixture("ado_tfs_tools_list.json")
    _s, _a, evidence, _fp = classify_inventory(
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_untested=fixture.get("declared_untested"),
        client_identity=fixture.get("client_identity"),
        client_version=fixture.get("client_version"),
    )
    create = next(row for row in evidence if row.operation == "create_work_item")
    assert create.verification_status == "schema_supported"
    decision = authorize_capability_probe(
        operation="create_work_item",
        evidence=create,
        isolation_confirmed=True,
        human_approved=True,
        project_ref="ADO-PROBE",
    )
    assert decision.handoff_ok is True
