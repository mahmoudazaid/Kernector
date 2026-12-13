"""ReconcileProjectRelationships outcomes, checkpoints, sink, rebuild (#376)."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.relationship.record import encode_record_watermark
from application.relationship.reconcile import (
    ChangeEventSink,
    ReconcileCounters,
    ReconcileProjectRelationships,
    RelationshipChangeEvent,
    association_checkpoint_key,
    metadata_checkpoint_key,
    provider_orphan_checkpoint_key,
    source_removed_checkpoint_key,
)
from domain.artifact.models import ArtifactRef
from domain.knowledge import SourceDocument, SourceMetadata, SourceReference
from domain.relationship.models import (
    ORIGIN_DETERMINISTIC,
    ORIGIN_PROVIDER_DECLARED,
    VERIFICATION_VERIFIED,
    EvidenceRef,
)
from domain.relationship.ports import (
    RECONCILE_CHECKPOINT_COMPLETED,
    RECONCILE_CHECKPOINT_PENDING,
    RECONCILE_KIND_PROVIDER_ORPHAN,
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


def _watermark(fingerprint: str, revision: str, *project_ids: str) -> str:
    return encode_record_watermark(fingerprint, revision, project_ids)


@pytest.fixture
def store(tmp_path: Path) -> SqlRelationshipStore:
    return SqlRelationshipStore(tmp_path / "catalog.sqlite", "ws-a")


class _RecordingSink:
    def __init__(self) -> None:
        self.events: list[RelationshipChangeEvent] = []

    def emit(self, event: RelationshipChangeEvent) -> None:
        self.events.append(event)


class _BoomSink:
    def emit(self, event: RelationshipChangeEvent) -> None:
        raise RuntimeError("sink down")


def test_after_provider_record_orphans_and_completes_checkpoint(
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
    fp = "fp-after"
    store.set_record_watermark(source, _watermark(fp, "rev-1", "prj_orders"))
    sink = _RecordingSink()
    reconcile = ReconcileProjectRelationships(store, sink=sink)

    counters = reconcile.after_provider_record(
        source,
        revision="rev-1",
        keep_relationship_ids=frozenset({kept.relationship_id}),
        links_fingerprint=fp,
    )

    assert counters.orphan_closed == 1
    assert counters.sink_emitted == 1
    assert store.get(kept.relationship_id).freshness == "current"
    assert store.get(orphan.relationship_id).freshness == "stale"
    key = provider_orphan_checkpoint_key(
        source, revision="rev-1", links_fingerprint=fp
    )
    assert store.get_reconcile_checkpoint(key).status == RECONCILE_CHECKPOINT_COMPLETED
    # Idempotent replay
    again = reconcile.after_provider_record(
        source,
        revision="rev-1",
        keep_relationship_ids=frozenset({kept.relationship_id}),
        links_fingerprint=fp,
    )
    assert again == ReconcileCounters()
    assert len(sink.events) == 1


def test_stale_outcome_skipped_when_watermark_mismatches(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    store.set_record_watermark(source, _watermark("fp-new", "rev-2", "prj_orders"))
    reconcile = ReconcileProjectRelationships(store)

    counters = reconcile.after_provider_record(
        source,
        revision="rev-1",
        keep_relationship_ids=frozenset(),
        links_fingerprint="fp-old",
    )

    assert counters.skipped_stale_outcome == 1
    assert (
        store.get_reconcile_checkpoint(
            provider_orphan_checkpoint_key(
                source, revision="rev-1", links_fingerprint="fp-old"
            )
        )
        is None
    )


def test_partial_record_without_watermark_forbids_orphan_close(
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
    reconcile = ReconcileProjectRelationships(store)

    counters = reconcile.after_provider_record(
        source,
        revision="rev-1",
        keep_relationship_ids=frozenset(),
        links_fingerprint="fp-partial",
    )

    assert counters.skipped_stale_outcome == 1
    assert store.get(orphan.relationship_id).freshness == "current"


def test_drain_pending_after_crash_before_completed(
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
    fp = "fp-1"
    store.set_record_watermark(source, _watermark(fp, "rev-1", "prj_orders"))
    key = provider_orphan_checkpoint_key(
        source, revision="rev-1", links_fingerprint=fp
    )
    store.put_reconcile_checkpoint(
        checkpoint_key=key,
        status=RECONCILE_CHECKPOINT_PENDING,
        revision="rev-1",
        links_fingerprint=fp,
        source_type=source.source_type,
        source_id=source.source_id,
        kind=RECONCILE_KIND_PROVIDER_ORPHAN,
        payload='{"keep_ids":[]}',
    )
    reconcile = ReconcileProjectRelationships(store)

    counters = reconcile.drain_pending()

    assert counters.pending_drained == 1
    assert counters.orphan_closed == 1
    assert store.get(orphan.relationship_id).freshness == "stale"
    assert store.get_reconcile_checkpoint(key).status == RECONCILE_CHECKPOINT_COMPLETED


def test_on_source_removed_invalidates_and_clears_watermark(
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
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=1"),
        seen_at="2026-10-01T12:00:00Z",
    )
    store.set_record_watermark(source, _watermark("fp", "rev-1", "prj_orders"))
    reconcile = ReconcileProjectRelationships(store)

    counters = reconcile.on_source_removed(source)

    assert counters.source_removed == 1
    assert store.get(edge.relationship_id).freshness == "removed"
    assert store.get_record_watermark(source) is None
    key = source_removed_checkpoint_key(source)
    assert store.get_reconcile_checkpoint(key).status == RECONCILE_CHECKPOINT_COMPLETED


def test_on_metadata_updated_no_content_reextract(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    reconcile = ReconcileProjectRelationships(store)

    counters = reconcile.on_metadata_updated(source, revision="rev-meta")

    assert counters.metadata_updated == 1
    key = metadata_checkpoint_key(source, revision="rev-meta")
    assert store.get_reconcile_checkpoint(key).status == RECONCILE_CHECKPOINT_COMPLETED


def test_association_confirmed_clears_removal_and_watermarks(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    store.set_record_watermark(source, _watermark("fp", "rev-1", "prj_orders"))
    reconcile = ReconcileProjectRelationships(store)
    remove_key = association_checkpoint_key(
        "prj_orders", scope_token="gh-1/repo/acme/lib"
    )
    store.put_reconcile_checkpoint(
        checkpoint_key=remove_key,
        status=RECONCILE_CHECKPOINT_COMPLETED,
        project_id="prj_orders",
        kind="association",
    )

    counters = reconcile.on_association_confirmed(
        "prj_orders",
        (source,),
        scope_token="gh-1/repo/acme/lib",
    )

    assert counters == ReconcileCounters()
    assert store.get_reconcile_checkpoint(remove_key) is None
    assert store.get_record_watermark(source) is None
    key = association_checkpoint_key(
        "prj_orders", scope_token="confirm:gh-1/repo/acme/lib"
    )
    assert store.get_reconcile_checkpoint(key).status == RECONCILE_CHECKPOINT_COMPLETED
    # Second remove of the same scope must run again.
    edge = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-123"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=1"),
        seen_at="2026-10-01T12:00:00Z",
    )
    again = reconcile.on_association_removed(
        "prj_orders", (source,), scope_token="gh-1/repo/acme/lib"
    )
    assert again.association_scoped == 1
    assert store.get(edge.relationship_id).freshness == "stale"


def test_source_restored_allows_second_removal(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    reconcile = ReconcileProjectRelationships(store)
    edge = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-123"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=1"),
        seen_at="2026-10-01T12:00:00Z",
    )
    first = reconcile.on_source_removed(source)
    assert first.source_removed == 1
    reconcile.on_source_restored(source)
    store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-123"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=1"),
        seen_at="2026-10-01T12:00:00Z",
    )
    second = reconcile.on_source_removed(source)
    assert second.source_removed == 1
    assert store.get(edge.relationship_id).freshness == "removed"


def test_provider_orphan_spares_deterministic_match_edges(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    provider = store.upsert_from_evidence(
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
    match = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="implements",
        object=_ref("gh-1/repo/acme/lib:path/File.robot"),
        origin=ORIGIN_DETERMINISTIC,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=EvidenceRef(
            source=source,
            revision="rev-1",
            locator="match=key",
            extractor_id="match_project_references",
        ),
        seen_at="2026-10-01T12:00:00Z",
    )
    store.set_record_watermark(source, _watermark("fp", "rev-1", "prj_orders"))
    reconcile = ReconcileProjectRelationships(store)
    counters = reconcile.after_provider_record(
        source,
        revision="rev-1",
        keep_relationship_ids=frozenset(),
        links_fingerprint="fp",
    )
    assert counters.orphan_closed == 1
    assert store.get(provider.relationship_id).freshness == "stale"
    assert store.get(match.relationship_id).freshness == "current"
    placeholder = store.get(provider.relationship_id).evidence
    assert len(placeholder) == 1
    assert placeholder[0].revision == "invalidated:rev-1"
    assert placeholder[0].extractor_id == "jira_explicit_links"


def test_association_remove_scopes_project_and_writes_pending(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    in_project = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-123"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=1"),
        seen_at="2026-10-01T12:00:00Z",
    )
    other = store.upsert_from_evidence(
        project_id="prj_other",
        subject=_ref("inst/PROJ:PROJ-140"),
        relation_type="tests",
        object=_ref("inst/PROJ:PROJ-456"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=2"),
        seen_at="2026-10-01T12:00:00Z",
    )
    store.set_record_watermark(source, _watermark("fp", "rev-1", "prj_orders"))
    reconcile = ReconcileProjectRelationships(store)

    counters = reconcile.on_association_removed(
        "prj_orders",
        (source,),
        scope_token="gh-1/repo/acme/lib",
    )

    assert counters.association_scoped == 1
    assert store.get(in_project.relationship_id).freshness == "stale"
    assert store.get(other.relationship_id).freshness == "current"
    assert store.get_record_watermark(source) is None
    key = association_checkpoint_key("prj_orders", scope_token="gh-1/repo/acme/lib")
    assert store.get_reconcile_checkpoint(key).status == RECONCILE_CHECKPOINT_COMPLETED


def test_sink_failure_does_not_block_completed(
    store: SqlRelationshipStore,
) -> None:
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    store.set_record_watermark(source, _watermark("fp", "rev-1", "prj_orders"))
    reconcile = ReconcileProjectRelationships(store, sink=_BoomSink())

    counters = reconcile.after_provider_record(
        source,
        revision="rev-1",
        keep_relationship_ids=frozenset(),
        links_fingerprint="fp",
    )

    assert counters.orphan_closed == 1
    assert counters.sink_failed == 1
    key = provider_orphan_checkpoint_key(
        source, revision="rev-1", links_fingerprint="fp"
    )
    assert store.get_reconcile_checkpoint(key).status == RECONCILE_CHECKPOINT_COMPLETED


def test_rebuild_fail_closed_without_live_document(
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
        evidence=_evidence("inst/PROJ:PROJ-140", locator="link=1"),
        seen_at="2026-10-01T12:00:00Z",
    )
    reconcile = ReconcileProjectRelationships(
        store,
        project_sources=lambda _pid: (source,),
        fetch_document=lambda _ref: None,
        record_execute=lambda _doc: frozenset(),
    )

    result = reconcile.rebuild_project_relationships("prj_orders")

    assert result.counters.rebuild_failed_closed == 1
    assert result.incomplete_sources == (source,)
    assert store.get(edge.relationship_id).freshness == "current"


def test_rebuild_uses_live_document_and_orphan_closes(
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
    live = SourceDocument(
        SourceMetadata(
            reference=source,
            title="x",
            provider="jira",
            content_format="text/plain",
        ),
        "body",
    )
    fp = "fp-rebuild"

    def record_execute(document: SourceDocument) -> frozenset[str]:
        assert document is live
        store.set_record_watermark(source, _watermark(fp, "rev-1", "prj_orders"))
        return frozenset({kept.relationship_id})

    reconcile = ReconcileProjectRelationships(
        store,
        project_sources=lambda _pid: (source,),
        fetch_document=lambda _ref: live,
        record_execute=record_execute,
    )

    result = reconcile.rebuild_project_relationships("prj_orders")

    assert result.counters.rebuild_recorded == 1
    assert result.counters.orphan_closed == 1
    assert result.incomplete_sources == ()
    assert store.get(kept.relationship_id).freshness == "current"
    assert store.get(orphan.relationship_id).freshness == "stale"


def test_change_event_sink_protocol_is_structural() -> None:
    sink: ChangeEventSink = _RecordingSink()
    sink.emit(
        RelationshipChangeEvent(kind="provider_orphan", source_id="x", source_type="jira")
    )
