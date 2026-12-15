"""Trust gate, handoff protocol, and outcome semantics seams (#649)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from spikes.external_mcp_649.fixture_loader import load_fixture
from spikes.external_mcp_649.handoff import HandoffStore, payload_hash
from spikes.external_mcp_649.inventory import classify_inventory, mark_runtime_verified
from spikes.external_mcp_649.models import CapabilityEvidence
from spikes.external_mcp_649.outcomes import (
    elevate_client_report,
    record_ambiguous,
    record_client_reported,
    record_created,
    record_handed_off,
)
from spikes.external_mcp_649.trust_gate import (
    evaluate_trust,
    merge_conflict,
    metadata_is_fresh,
)


def _create_evidence(status: str = "schema_supported") -> CapabilityEvidence:
    fixture = load_fixture("jira_cloud_tools_list.json")
    _s, _a, evidence, _fp = classify_inventory(
        discovered_tools=fixture["tools"],
        explicit_mappings=fixture["explicit_mappings"],
        declared_untested=fixture.get("declared_untested"),
        client_identity=fixture.get("client_identity"),
        client_version=fixture.get("client_version"),
        workspace_id="ws-1",
        project_ref="PROJ",
        destination="jira:PROJ:Story",
    )
    create = next(row for row in evidence if row.operation == "create_work_item")
    if status == "runtime_verified":
        return mark_runtime_verified(
            create,
            workspace_id="ws-1",
            project_ref="PROJ",
            destination="jira:PROJ:Story",
        )
    if status == create.verification_status:
        return create
    return CapabilityEvidence(
        operation=create.operation,
        tool_identity=create.tool_identity,
        schema_evidence=create.schema_evidence,
        evidence_tier="declared" if status == "untested" else create.evidence_tier,
        verification_status=status,  # type: ignore[arg-type]
        provenance=create.provenance,
        completeness=create.completeness,
        mapping_kind=create.mapping_kind,
        client_identity=create.client_identity,
        client_version=create.client_version,
        workspace_id="ws-1",
        project_ref="PROJ",
        destination="jira:PROJ:Story",
    )


def test_schema_supported_create_blocks_handoff() -> None:
    decision = evaluate_trust(
        metadata_provenance="native_discovery",
        metadata_complete=True,
        create_evidence=_create_evidence("schema_supported"),
    )
    assert decision.draft_ok is True
    assert decision.handoff_ok is False
    assert any("not_runtime_verified" in reason for reason in decision.reasons)


def test_runtime_verified_create_allows_handoff() -> None:
    now = datetime.now(timezone.utc)
    decision = evaluate_trust(
        metadata_provenance="native_discovery",
        metadata_complete=True,
        create_evidence=_create_evidence("runtime_verified"),
        expected_workspace_id="ws-1",
        expected_project_ref="PROJ",
        expected_destination="jira:PROJ:Story",
        metadata_fetched_at=now,
        revalidation_due_at=now + timedelta(hours=1),
        now=now,
    )
    assert decision.draft_ok is True
    assert decision.handoff_ok is True


def test_wrong_operation_evidence_blocks_handoff() -> None:
    create = _create_evidence("runtime_verified")
    search = CapabilityEvidence(
        operation="search_work_items",
        tool_identity=create.tool_identity,
        schema_evidence=create.schema_evidence,
        evidence_tier="runtime_verified",
        verification_status="runtime_verified",
        provenance="live_probe",
        completeness="partial",
        mapping_kind="explicit",
        workspace_id="ws-1",
        project_ref="PROJ",
        destination="jira:PROJ:Story",
    )
    decision = evaluate_trust(
        metadata_provenance="native_discovery",
        metadata_complete=True,
        create_evidence=search,
    )
    assert decision.handoff_ok is False
    assert "create_evidence_wrong_operation" in decision.reasons


def test_user_supplied_metadata_blocks_handoff() -> None:
    decision = evaluate_trust(
        metadata_provenance="user_supplied",
        metadata_complete=True,
        create_evidence=_create_evidence("runtime_verified"),
    )
    assert decision.draft_ok is True
    assert decision.handoff_ok is False


def test_scope_and_ttl_block_handoff() -> None:
    now = datetime.now(timezone.utc)
    decision = evaluate_trust(
        metadata_provenance="native_discovery",
        metadata_complete=True,
        create_evidence=_create_evidence("runtime_verified"),
        expected_workspace_id="other-ws",
        now=now,
    )
    assert decision.handoff_ok is False
    assert "create_evidence_workspace_mismatch" in decision.reasons

    decision = evaluate_trust(
        metadata_provenance="native_discovery",
        metadata_complete=True,
        create_evidence=_create_evidence("runtime_verified"),
        expected_workspace_id="ws-1",
        expected_project_ref="PROJ",
        expected_destination="jira:PROJ:Story",
        revalidation_due_at=now - timedelta(seconds=1),
        now=now,
    )
    assert decision.handoff_ok is False
    assert "capability_revalidation_due" in decision.reasons

    decision = evaluate_trust(
        metadata_provenance="native_discovery",
        metadata_complete=True,
        create_evidence=_create_evidence("runtime_verified"),
        expected_workspace_id="ws-1",
        expected_project_ref="PROJ",
        expected_destination="jira:PROJ:Story",
        metadata_fetched_at=now + timedelta(days=3650),
        now=now,
    )
    assert decision.handoff_ok is False
    assert "metadata_stale_or_future" in decision.reasons
    assert metadata_is_fresh(now + timedelta(days=1), now=now) is False


def test_recommendations_never_authorize_handoff() -> None:
    decision = evaluate_trust(
        metadata_provenance="project_evidence_recommendation",
        metadata_complete=True,
        create_evidence=_create_evidence("runtime_verified"),
    )
    assert decision.draft_ok is True
    assert decision.handoff_ok is False


def test_incomplete_meta_blocks_handoff_not_draft() -> None:
    decision = evaluate_trust(
        metadata_provenance="native_discovery",
        metadata_complete=False,
        create_evidence=_create_evidence("runtime_verified"),
    )
    assert decision.draft_ok is True
    assert decision.handoff_ok is False


def test_unmapped_create_blocks_handoff() -> None:
    decision = evaluate_trust(
        metadata_provenance="native_discovery",
        metadata_complete=True,
        create_evidence=_create_evidence("unmapped"),
    )
    assert decision.handoff_ok is False


def test_conflict_blocks_handoff() -> None:
    conflict, keys = merge_conflict({"priority": "High"}, {"priority": "Low"})
    assert conflict is True
    assert keys == ("priority",)
    decision = evaluate_trust(
        metadata_provenance="native_discovery",
        metadata_complete=True,
        create_evidence=_create_evidence("runtime_verified"),
        conflicting_sources=True,
    )
    assert decision.handoff_ok is False


def test_injection_like_metadata_blocks_draft() -> None:
    decision = evaluate_trust(
        metadata_provenance="client_supplied",
        metadata_complete=True,
        create_evidence=_create_evidence("runtime_verified"),
        injection_like_metadata=True,
    )
    assert decision.draft_ok is False
    assert decision.handoff_ok is False


def test_handoff_consume_once_and_reject_replay_expire_mismatch() -> None:
    store = HandoffStore()
    now = datetime.now(timezone.utc)
    digest = payload_hash('{"summary":"x"}')
    snap = "abc123"
    handoff = store.issue(
        workspace_id="ws-1",
        user_id="user-1",
        project_ref="PROJ",
        approved_payload_hash=digest,
        metadata_snapshot_ref="meta-1",
        metadata_provenance="client_supplied",
        metadata_fetched_at=now,
        capability_tool_key="jira_cloud_mcp",
        capability_snapshot_hash=snap,
        destination="jira:PROJ:Story",
        now=now,
    )
    consumed = store.consume(
        handoff.handoff_id,
        workspace_id="ws-1",
        user_id="user-1",
        approved_payload_hash=digest,
        capability_snapshot_hash=snap,
        now=now,
    )
    assert consumed.consumed is True
    assert consumed.capability_snapshot_hash == snap
    with pytest.raises(ValueError, match="handoff_already_consumed"):
        store.consume(
            handoff.handoff_id,
            workspace_id="ws-1",
            user_id="user-1",
            approved_payload_hash=digest,
            capability_snapshot_hash=snap,
            now=now,
        )

    again = store.issue(
        workspace_id="ws-1",
        user_id="user-1",
        project_ref="PROJ",
        approved_payload_hash=digest,
        metadata_snapshot_ref="meta-1",
        metadata_provenance="client_supplied",
        metadata_fetched_at=now,
        capability_tool_key="jira_cloud_mcp",
        capability_snapshot_hash=snap,
        destination="jira:PROJ:Story",
        now=now,
    )
    with pytest.raises(ValueError, match="handoff_capability_snapshot_mismatch"):
        store.consume(
            again.handoff_id,
            workspace_id="ws-1",
            user_id="user-1",
            approved_payload_hash=digest,
            capability_snapshot_hash="stale-snap",
            now=now,
        )

    expired = store.issue(
        workspace_id="ws-1",
        user_id="user-1",
        project_ref="PROJ",
        approved_payload_hash=digest,
        metadata_snapshot_ref="meta-1",
        metadata_provenance="client_supplied",
        metadata_fetched_at=now,
        capability_tool_key="jira_cloud_mcp",
        capability_snapshot_hash=snap,
        destination="jira:PROJ:Story",
        ttl_seconds=1,
        now=now,
    )
    with pytest.raises(ValueError, match="handoff_expired"):
        store.consume(
            expired.handoff_id,
            workspace_id="ws-1",
            user_id="user-1",
            approved_payload_hash=digest,
            capability_snapshot_hash=snap,
            now=now + timedelta(seconds=5),
        )


def test_client_reported_is_not_verified_created() -> None:
    handed = record_handed_off("h1")
    assert handed.is_verified_success is False
    reported = record_client_reported(
        handoff_id="h1", claimed_identifier="PROJ-1", detail="client claim"
    )
    assert reported.is_verified_success is False
    assert reported.verification_source is None
    with pytest.raises(ValueError, match="external_client_report_insufficient"):
        record_created(
            identifier="PROJ-1",
            verification_source="external_client_report",
            handoff_id="h1",
        )
    created = elevate_client_report(
        reported, verification_source="reconciliation"
    )
    assert created.is_verified_success is True
    ambiguous = record_ambiguous(detail="timeout after client call", handoff_id="h1")
    assert ambiguous.tag == "ambiguous"
    assert ambiguous.is_verified_success is False
