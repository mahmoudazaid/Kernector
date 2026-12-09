"""Selective provider-orphan invalidation and reconfirm CAS (#376)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from domain.artifact.models import ArtifactRef
from domain.knowledge import SourceReference
from domain.relationship.errors import RelationshipInputError
from domain.relationship.models import (
    ORIGIN_PROVIDER_DECLARED,
    VERIFICATION_REJECTED,
    VERIFICATION_VERIFIED,
    EvidenceRef,
)
from infrastructure.relationship.sql_store import SqlRelationshipStore


def _ref(source_id: str) -> ArtifactRef:
    return ArtifactRef(SourceReference(source_id, "jira"))


def _evidence(
    source_id: str,
    *,
    locator: str,
    revision: str = "rev-1",
) -> EvidenceRef:
    return EvidenceRef(
        source=SourceReference(source_id, "jira"),
        revision=revision,
        locator=locator,
        extractor_id="jira_explicit_links",
    )


@pytest.fixture
def store(tmp_path: Path) -> SqlRelationshipStore:
    return SqlRelationshipStore(tmp_path / "catalog.sqlite", "ws-a")


def test_same_revision_fingerprint_change_orphans_vanished_link_only(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    kept = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-123"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=keep"),
        seen_at="2026-10-01T12:00:00Z",
    )
    orphan = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-999"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=gone"),
        seen_at="2026-10-01T12:00:00Z",
    )
    # Same revision watermark already matches both; mark_stale_for_evidence
    # would no-op. Selective orphan-close uses the keep-set.
    store.set_record_watermark(source, "fp-after", kind="provider_declared")

    store.invalidate_provider_orphans(
        source=source,
        revision="rev-1",
        keep_relationship_ids=frozenset({kept.relationship_id}),
    )

    assert store.get(kept.relationship_id).freshness == "current"
    assert store.get(orphan.relationship_id).freshness == "stale"


def test_mark_stale_for_evidence_insufficient_for_same_revision_orphans(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    orphan = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-999"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=gone"),
        seen_at="2026-10-01T12:00:00Z",
    )

    store.mark_stale_for_evidence(source, "rev-1")

    assert store.get(orphan.relationship_id).freshness == "current"


def test_multi_source_survivor_stays_current_when_one_source_orphans(
    store: SqlRelationshipStore,
) -> None:
    source_a = SourceReference("inst/PROJ:PROJ-140", "jira")
    edge = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-123"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=A"),
        seen_at="2026-10-01T12:00:00Z",
    )
    store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-123"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:OTHER:X", locator="link=B"),
        seen_at="2026-10-01T12:05:00Z",
    )

    store.invalidate_provider_orphans(
        source=source_a,
        revision="rev-1",
        keep_relationship_ids=frozenset(),
    )

    loaded = store.get(edge.relationship_id)
    assert loaded is not None
    assert loaded.freshness == "current"
    assert loaded.needs_reconfirmation is False


def test_human_confirmed_orphan_sets_needs_reconfirmation(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    edge = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-123"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=A"),
        seen_at="2026-10-01T12:00:00Z",
    )
    rejected = store.apply_decision(
        edge.relationship_id,
        verification=VERIFICATION_REJECTED,
        actor="alice",
        at=datetime(2026, 10, 2, tzinfo=timezone.utc),
        expected_version=1,
    )
    decided = store.apply_decision(
        edge.relationship_id,
        verification=VERIFICATION_VERIFIED,
        actor="alice",
        at=datetime(2026, 10, 3, tzinfo=timezone.utc),
        expected_version=rejected.decision_version,
    )
    assert decided.verification == VERIFICATION_VERIFIED

    store.invalidate_provider_orphans(
        source=source,
        revision="rev-1",
        keep_relationship_ids=frozenset(),
        human_confirmed_ids=frozenset({edge.relationship_id}),
    )

    loaded = store.get(edge.relationship_id)
    assert loaded is not None
    assert loaded.freshness == "stale"
    assert loaded.needs_reconfirmation is True
    assert loaded.first_seen_at == edge.first_seen_at


def test_reconfirm_requires_current_evidence_and_cas(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    edge = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-123"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=A"),
        seen_at="2026-10-01T12:00:00Z",
    )
    store.invalidate_provider_orphans(
        source=source,
        revision="rev-1",
        keep_relationship_ids=frozenset(),
        human_confirmed_ids=frozenset({edge.relationship_id}),
    )
    flagged = store.get(edge.relationship_id)
    assert flagged is not None
    assert flagged.needs_reconfirmation is True

    with pytest.raises(RelationshipInputError, match="current evidence"):
        store.reconfirm_decision(
            edge.relationship_id,
            actor="bob",
            at=datetime(2026, 11, 1, tzinfo=timezone.utc),
            expected_version=flagged.decision_version,
            expected_evidence_fingerprint="empty",
        )

    # Restore current evidence then reconfirm.
    store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-123"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=A", revision="rev-2"),
        seen_at="2026-11-01T12:00:00Z",
    )
    # Flag must survive evidence return.
    mid = store.get(edge.relationship_id)
    assert mid is not None
    assert mid.needs_reconfirmation is True

    fingerprint = store.evidence_fingerprint(edge.relationship_id)
    reconfirmed = store.reconfirm_decision(
        edge.relationship_id,
        actor="bob",
        at=datetime(2026, 11, 1, tzinfo=timezone.utc),
        expected_version=mid.decision_version,
        expected_evidence_fingerprint=fingerprint,
    )
    assert reconfirmed.needs_reconfirmation is False
    assert reconfirmed.freshness == "current"
    assert reconfirmed.decision_actor == "bob"
    assert reconfirmed.first_seen_at == edge.first_seen_at

    with pytest.raises(RelationshipInputError, match="conflict"):
        store.reconfirm_decision(
            edge.relationship_id,
            actor="carol",
            at=datetime(2026, 11, 2, tzinfo=timezone.utc),
            expected_version=mid.decision_version,
            expected_evidence_fingerprint=fingerprint,
        )


def test_checkpoint_pending_and_completed_round_trip(
    store: SqlRelationshipStore,
) -> None:
    store.put_reconcile_checkpoint(
        checkpoint_key="removal:jira:inst/PROJ:PROJ-140",
        status="pending",
        revision="rev-1",
        links_fingerprint=None,
        project_id="prj_orders",
        source_type="jira",
        source_id="inst/PROJ:PROJ-140",
        kind="source_removed",
    )
    pending = store.list_reconcile_checkpoints(status="pending")
    assert len(pending) == 1
    assert pending[0].checkpoint_key == "removal:jira:inst/PROJ:PROJ-140"

    store.put_reconcile_checkpoint(
        checkpoint_key="removal:jira:inst/PROJ:PROJ-140",
        status="completed",
        revision="rev-1",
        links_fingerprint=None,
        project_id="prj_orders",
        source_type="jira",
        source_id="inst/PROJ:PROJ-140",
        kind="source_removed",
    )
    assert store.list_reconcile_checkpoints(status="pending") == ()
    done = store.get_reconcile_checkpoint("removal:jira:inst/PROJ:PROJ-140")
    assert done is not None
    assert done.status == "completed"
