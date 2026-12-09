"""Reconcile project relationships after sync / association outcomes (#376).

Owns selective orphan invalidation, source-removal / association freshness,
durable PENDING/COMPLETED checkpoints, optional best-effort ChangeEventSink,
and operator rebuild. Does not re-run Record/Match when extract watermarks
already match the target fingerprint.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from application.observability import log_operation
from application.relationship.record import parse_record_watermark
from domain.knowledge import SourceDocument, SourceReference
from domain.relationship.ports import (
    RECONCILE_CHECKPOINT_COMPLETED,
    RECONCILE_CHECKPOINT_PENDING,
    RECONCILE_KIND_ASSOCIATION,
    RECONCILE_KIND_METADATA,
    RECONCILE_KIND_PROVIDER_ORPHAN,
    RECONCILE_KIND_SOURCE_REMOVED,
    RelationshipStore,
)

logger = logging.getLogger(__name__)

RecordExecute = Callable[[SourceDocument], frozenset[str] | None]
MatchExecute = Callable[[SourceDocument], None]
FetchDocument = Callable[[SourceReference], SourceDocument | None]
ProjectSources = Callable[[str], Sequence[SourceReference]]


@dataclass(frozen=True, slots=True)
class ReconcileCounters:
    """Observability counters for one reconcile pass."""

    orphan_closed: int = 0
    source_removed: int = 0
    association_scoped: int = 0
    metadata_updated: int = 0
    pending_drained: int = 0
    skipped_stale_outcome: int = 0
    rebuild_recorded: int = 0
    rebuild_failed_closed: int = 0
    sink_emitted: int = 0
    sink_failed: int = 0

    def merge(self, other: ReconcileCounters) -> ReconcileCounters:
        return ReconcileCounters(
            orphan_closed=self.orphan_closed + other.orphan_closed,
            source_removed=self.source_removed + other.source_removed,
            association_scoped=self.association_scoped + other.association_scoped,
            metadata_updated=self.metadata_updated + other.metadata_updated,
            pending_drained=self.pending_drained + other.pending_drained,
            skipped_stale_outcome=(
                self.skipped_stale_outcome + other.skipped_stale_outcome
            ),
            rebuild_recorded=self.rebuild_recorded + other.rebuild_recorded,
            rebuild_failed_closed=(
                self.rebuild_failed_closed + other.rebuild_failed_closed
            ),
            sink_emitted=self.sink_emitted + other.sink_emitted,
            sink_failed=self.sink_failed + other.sink_failed,
        )


@dataclass(frozen=True, slots=True)
class RebuildResult:
    """Operator rebuild outcome; fail-closed sources never invent removals."""

    counters: ReconcileCounters
    incomplete_sources: tuple[SourceReference, ...] = ()
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RelationshipChangeEvent:
    """Best-effort in-process notification after a real transition (#376)."""

    kind: str
    source_type: str | None = None
    source_id: str | None = None
    project_id: str | None = None
    relationship_id: str | None = None
    detail: Mapping[str, object] = field(default_factory=dict)


class ChangeEventSink(Protocol):
    """Optional best-effort sink — not durable, not exactly-once (#344 owns history)."""

    def emit(self, event: RelationshipChangeEvent) -> None: ...


def provider_orphan_checkpoint_key(
    source: SourceReference,
    *,
    revision: str,
    links_fingerprint: str,
) -> str:
    return (
        f"{RECONCILE_KIND_PROVIDER_ORPHAN}:"
        f"{source.source_type}:{source.source_id}:{revision}:{links_fingerprint}"
    )


def source_removed_checkpoint_key(source: SourceReference) -> str:
    return (
        f"{RECONCILE_KIND_SOURCE_REMOVED}:"
        f"{source.source_type}:{source.source_id}"
    )


def association_checkpoint_key(project_id: str, *, scope_token: str) -> str:
    return f"{RECONCILE_KIND_ASSOCIATION}:{project_id}:{scope_token}"


def metadata_checkpoint_key(source: SourceReference, *, revision: str) -> str:
    return (
        f"{RECONCILE_KIND_METADATA}:"
        f"{source.source_type}:{source.source_id}:{revision}"
    )


class ReconcileProjectRelationships:
    """Selective invalidation / freshness / checkpoints after sync outcomes."""

    def __init__(
        self,
        store: RelationshipStore,
        *,
        sink: ChangeEventSink | None = None,
        record_execute: RecordExecute | None = None,
        match_execute: MatchExecute | None = None,
        fetch_document: FetchDocument | None = None,
        project_sources: ProjectSources | None = None,
    ) -> None:
        self._store = store
        self._sink = sink
        self._record_execute = record_execute
        self._match_execute = match_execute
        self._fetch_document = fetch_document
        self._project_sources = project_sources

    def after_provider_record(
        self,
        source: SourceReference,
        *,
        revision: str,
        keep_relationship_ids: frozenset[str],
        links_fingerprint: str | None = None,
    ) -> ReconcileCounters:
        """Orphan-close provider edges after a successful provider Record pass.

        No-op when the provider watermark does not match ``revision`` /
        ``links_fingerprint`` (partial Record without watermark, or stale
        outcome). Does not touch deterministic Match evidence.
        """
        fingerprint = links_fingerprint
        if fingerprint is None:
            fingerprint = self._fingerprint_from_watermark(source, revision=revision)
        if fingerprint is None:
            return ReconcileCounters(skipped_stale_outcome=1)
        if not self._provider_watermark_matches(
            source, revision=revision, links_fingerprint=fingerprint
        ):
            return ReconcileCounters(skipped_stale_outcome=1)

        key = provider_orphan_checkpoint_key(
            source, revision=revision, links_fingerprint=fingerprint
        )
        existing = self._store.get_reconcile_checkpoint(key)
        if (
            existing is not None
            and existing.status == RECONCILE_CHECKPOINT_COMPLETED
        ):
            return ReconcileCounters()

        payload = json.dumps(
            {"keep_ids": sorted(keep_relationship_ids)},
            separators=(",", ":"),
        )
        self._store.put_reconcile_checkpoint(
            checkpoint_key=key,
            status=RECONCILE_CHECKPOINT_PENDING,
            revision=revision,
            links_fingerprint=fingerprint,
            source_type=source.source_type,
            source_id=source.source_id,
            kind=RECONCILE_KIND_PROVIDER_ORPHAN,
            payload=payload,
        )
        self._store.invalidate_provider_orphans(
            source=source,
            revision=revision,
            keep_relationship_ids=keep_relationship_ids,
            loss="provider_orphan",
        )
        self._store.put_reconcile_checkpoint(
            checkpoint_key=key,
            status=RECONCILE_CHECKPOINT_COMPLETED,
            revision=revision,
            links_fingerprint=fingerprint,
            source_type=source.source_type,
            source_id=source.source_id,
            kind=RECONCILE_KIND_PROVIDER_ORPHAN,
            payload=payload,
        )
        counters = ReconcileCounters(orphan_closed=1)
        return counters.merge(
            self._emit(
                RelationshipChangeEvent(
                    kind=RECONCILE_KIND_PROVIDER_ORPHAN,
                    source_type=source.source_type,
                    source_id=source.source_id,
                    detail={"revision": revision, "links_fingerprint": fingerprint},
                )
            )
        )

    def on_source_removed(self, source: SourceReference) -> ReconcileCounters:
        """Invalidate all evidence from a durably removed source."""
        key = source_removed_checkpoint_key(source)
        existing = self._store.get_reconcile_checkpoint(key)
        if (
            existing is not None
            and existing.status == RECONCILE_CHECKPOINT_COMPLETED
        ):
            return ReconcileCounters()

        self._store.put_reconcile_checkpoint(
            checkpoint_key=key,
            status=RECONCILE_CHECKPOINT_PENDING,
            source_type=source.source_type,
            source_id=source.source_id,
            kind=RECONCILE_KIND_SOURCE_REMOVED,
        )
        self._store.invalidate_provider_orphans(
            source=source,
            revision="",
            keep_relationship_ids=frozenset(),
            loss="source_removed",
        )
        self._store.clear_record_watermark(source)
        self._store.put_reconcile_checkpoint(
            checkpoint_key=key,
            status=RECONCILE_CHECKPOINT_COMPLETED,
            source_type=source.source_type,
            source_id=source.source_id,
            kind=RECONCILE_KIND_SOURCE_REMOVED,
        )
        counters = ReconcileCounters(source_removed=1)
        return counters.merge(
            self._emit(
                RelationshipChangeEvent(
                    kind=RECONCILE_KIND_SOURCE_REMOVED,
                    source_type=source.source_type,
                    source_id=source.source_id,
                )
            )
        )

    def on_metadata_updated(
        self,
        source: SourceReference,
        *,
        revision: str,
    ) -> ReconcileCounters:
        """Mark metadata outcome reconciled (Record runs via sync hook)."""
        key = metadata_checkpoint_key(source, revision=revision)
        existing = self._store.get_reconcile_checkpoint(key)
        if (
            existing is not None
            and existing.status == RECONCILE_CHECKPOINT_COMPLETED
        ):
            return ReconcileCounters()

        self._store.put_reconcile_checkpoint(
            checkpoint_key=key,
            status=RECONCILE_CHECKPOINT_PENDING,
            revision=revision,
            source_type=source.source_type,
            source_id=source.source_id,
            kind=RECONCILE_KIND_METADATA,
        )
        # Locator rematch is a no-op mutation until a dedicated remapper exists;
        # checkpoint still marks the outcome reconciled.
        self._store.put_reconcile_checkpoint(
            checkpoint_key=key,
            status=RECONCILE_CHECKPOINT_COMPLETED,
            revision=revision,
            source_type=source.source_type,
            source_id=source.source_id,
            kind=RECONCILE_KIND_METADATA,
        )
        counters = ReconcileCounters(metadata_updated=1)
        return counters.merge(
            self._emit(
                RelationshipChangeEvent(
                    kind=RECONCILE_KIND_METADATA,
                    source_type=source.source_type,
                    source_id=source.source_id,
                    detail={"revision": revision},
                )
            )
        )

    def on_association_removed(
        self,
        project_id: str,
        sources: Sequence[SourceReference],
        *,
        scope_token: str,
    ) -> ReconcileCounters:
        """Association-scoped stale for evidence from ``sources`` in ``project_id``."""
        key = association_checkpoint_key(project_id, scope_token=scope_token)
        existing = self._store.get_reconcile_checkpoint(key)
        if (
            existing is not None
            and existing.status == RECONCILE_CHECKPOINT_COMPLETED
        ):
            return ReconcileCounters()

        payload = json.dumps(
            {
                "project_id": project_id,
                "scope_token": scope_token,
                "sources": [
                    {"source_type": s.source_type, "source_id": s.source_id}
                    for s in sources
                ],
            },
            separators=(",", ":"),
        )
        self._store.put_reconcile_checkpoint(
            checkpoint_key=key,
            status=RECONCILE_CHECKPOINT_PENDING,
            project_id=project_id,
            kind=RECONCILE_KIND_ASSOCIATION,
            payload=payload,
        )
        for source in sources:
            self._store.invalidate_provider_orphans(
                source=source,
                revision="",
                keep_relationship_ids=frozenset(),
                loss="association",
                project_id=project_id,
            )
            # Force Record + Match to re-run when the association returns.
            self._store.clear_record_watermark(source)
        self._store.put_reconcile_checkpoint(
            checkpoint_key=key,
            status=RECONCILE_CHECKPOINT_COMPLETED,
            project_id=project_id,
            kind=RECONCILE_KIND_ASSOCIATION,
            payload=payload,
        )
        counters = ReconcileCounters(association_scoped=1)
        return counters.merge(
            self._emit(
                RelationshipChangeEvent(
                    kind=RECONCILE_KIND_ASSOCIATION,
                    project_id=project_id,
                    detail={"scope_token": scope_token},
                )
            )
        )

    def on_association_confirmed(
        self,
        project_id: str,
        sources: Sequence[SourceReference] = (),
        *,
        scope_token: str,
    ) -> ReconcileCounters:
        """Clear prior removal episode + watermarks so sync can re-record."""
        # Allow a later remove of the same scope to run (not a COMPLETED no-op).
        self._store.clear_reconcile_checkpoint(
            association_checkpoint_key(project_id, scope_token=scope_token)
        )
        for source in sources:
            self._store.clear_record_watermark(source)
        key = association_checkpoint_key(
            project_id, scope_token=f"confirm:{scope_token}"
        )
        self._store.put_reconcile_checkpoint(
            checkpoint_key=key,
            status=RECONCILE_CHECKPOINT_COMPLETED,
            project_id=project_id,
            kind=RECONCILE_KIND_ASSOCIATION,
            payload=json.dumps(
                {"project_id": project_id, "scope_token": scope_token, "op": "confirm"},
                separators=(",", ":"),
            ),
        )
        return ReconcileCounters()

    def on_source_restored(self, source: SourceReference) -> None:
        """Clear a prior source_removed COMPLETED so a later removal can run."""
        self._store.clear_reconcile_checkpoint(source_removed_checkpoint_key(source))

    def drain_pending(self) -> ReconcileCounters:
        """Replay PENDING checkpoints (e.g. after ``skipped`` sync)."""
        pending = self._store.list_reconcile_checkpoints(
            status=RECONCILE_CHECKPOINT_PENDING
        )
        total = ReconcileCounters()
        for item in pending:
            drained = self._drain_one(item.checkpoint_key, item)
            total = total.merge(drained)
        return total

    def rebuild_project_relationships(
        self,
        project_id: str,
    ) -> RebuildResult:
        """Operator full re-derive from live SourceDocuments only.

        Unavailable / empty provider input → fail-closed for that source (no
        orphan-close, no invented removals).
        """
        if self._project_sources is None or self._fetch_document is None:
            return RebuildResult(
                counters=ReconcileCounters(),
                errors=("rebuild requires project_sources and fetch_document",),
            )
        if self._record_execute is None:
            return RebuildResult(
                counters=ReconcileCounters(),
                errors=("rebuild requires record_execute",),
            )

        incomplete: list[SourceReference] = []
        errors: list[str] = []
        counters = ReconcileCounters()
        for source in self._project_sources(project_id):
            try:
                document = self._fetch_document(source)
            except Exception as error:  # noqa: BLE001 — fail-closed per source
                incomplete.append(source)
                errors.append(f"{source.source_id}: {type(error).__name__}")
                counters = counters.merge(ReconcileCounters(rebuild_failed_closed=1))
                continue
            if document is None:
                incomplete.append(source)
                counters = counters.merge(ReconcileCounters(rebuild_failed_closed=1))
                continue
            try:
                keep = self._record_execute(document)
            except Exception as error:  # noqa: BLE001
                incomplete.append(source)
                errors.append(f"{source.source_id}: {type(error).__name__}")
                counters = counters.merge(ReconcileCounters(rebuild_failed_closed=1))
                continue
            if keep is None:
                # Watermark already current or no extractable links — not a removal.
                incomplete.append(source)
                counters = counters.merge(ReconcileCounters(rebuild_failed_closed=1))
                continue
            if self._match_execute is not None:
                try:
                    self._match_execute(document)
                except Exception as error:  # noqa: BLE001
                    log_operation(
                        logger,
                        operation="rebuild_match",
                        outcome="error",
                        level=logging.ERROR,
                        error_type=type(error).__name__,
                        source_id=source.source_id,
                    )
            raw_fp = self._store.get_record_watermark(source)
            parsed = parse_record_watermark(raw_fp) if raw_fp else None
            if parsed is None:
                incomplete.append(source)
                counters = counters.merge(ReconcileCounters(rebuild_failed_closed=1))
                continue
            fingerprint, revision, _, _ = parsed
            counters = counters.merge(
                self.after_provider_record(
                    source,
                    revision=revision,
                    keep_relationship_ids=keep,
                    links_fingerprint=fingerprint,
                )
            )
            counters = counters.merge(ReconcileCounters(rebuild_recorded=1))
        return RebuildResult(
            counters=counters,
            incomplete_sources=tuple(incomplete),
            errors=tuple(errors),
        )

    def _drain_one(self, key: str, item) -> ReconcileCounters:  # noqa: ANN001
        kind = item.kind
        if kind == RECONCILE_KIND_PROVIDER_ORPHAN:
            if (
                item.source_type is None
                or item.source_id is None
                or item.revision is None
                or item.links_fingerprint is None
            ):
                return ReconcileCounters()
            source = SourceReference(item.source_id, item.source_type)
            if not self._provider_watermark_matches(
                source,
                revision=item.revision,
                links_fingerprint=item.links_fingerprint,
            ):
                self._store.put_reconcile_checkpoint(
                    checkpoint_key=key,
                    status=RECONCILE_CHECKPOINT_COMPLETED,
                    revision=item.revision,
                    links_fingerprint=item.links_fingerprint,
                    source_type=item.source_type,
                    source_id=item.source_id,
                    kind=kind,
                    payload=item.payload,
                )
                return ReconcileCounters(skipped_stale_outcome=1)
            keep_ids: frozenset[str] = frozenset()
            if item.payload:
                try:
                    data = json.loads(item.payload)
                    keep_ids = frozenset(data.get("keep_ids", ()))
                except json.JSONDecodeError:
                    keep_ids = frozenset()
            self._store.invalidate_provider_orphans(
                source=source,
                revision=item.revision,
                keep_relationship_ids=keep_ids,
                loss="provider_orphan",
            )
            self._store.put_reconcile_checkpoint(
                checkpoint_key=key,
                status=RECONCILE_CHECKPOINT_COMPLETED,
                revision=item.revision,
                links_fingerprint=item.links_fingerprint,
                source_type=item.source_type,
                source_id=item.source_id,
                kind=kind,
                payload=item.payload,
            )
            return ReconcileCounters(pending_drained=1, orphan_closed=1)

        if kind == RECONCILE_KIND_SOURCE_REMOVED:
            if item.source_type is None or item.source_id is None:
                return ReconcileCounters()
            source = SourceReference(item.source_id, item.source_type)
            self._store.invalidate_provider_orphans(
                source=source,
                revision="",
                keep_relationship_ids=frozenset(),
                loss="source_removed",
            )
            self._store.clear_record_watermark(source)
            self._store.put_reconcile_checkpoint(
                checkpoint_key=key,
                status=RECONCILE_CHECKPOINT_COMPLETED,
                source_type=item.source_type,
                source_id=item.source_id,
                kind=kind,
            )
            return ReconcileCounters(pending_drained=1, source_removed=1)

        if kind == RECONCILE_KIND_ASSOCIATION:
            if item.payload is None or item.project_id is None:
                return ReconcileCounters()
            try:
                data = json.loads(item.payload)
            except json.JSONDecodeError:
                return ReconcileCounters()
            for raw in data.get("sources", ()):
                source = SourceReference(raw["source_id"], raw["source_type"])
                self._store.invalidate_provider_orphans(
                    source=source,
                    revision="",
                    keep_relationship_ids=frozenset(),
                    loss="association",
                    project_id=item.project_id,
                )
            self._store.put_reconcile_checkpoint(
                checkpoint_key=key,
                status=RECONCILE_CHECKPOINT_COMPLETED,
                project_id=item.project_id,
                kind=kind,
                payload=item.payload,
            )
            return ReconcileCounters(pending_drained=1, association_scoped=1)

        if kind == RECONCILE_KIND_METADATA:
            self._store.put_reconcile_checkpoint(
                checkpoint_key=key,
                status=RECONCILE_CHECKPOINT_COMPLETED,
                revision=item.revision,
                source_type=item.source_type,
                source_id=item.source_id,
                kind=kind,
            )
            return ReconcileCounters(pending_drained=1, metadata_updated=1)

        return ReconcileCounters()

    def _provider_watermark_matches(
        self,
        source: SourceReference,
        *,
        revision: str,
        links_fingerprint: str,
    ) -> bool:
        raw = self._store.get_record_watermark(source)
        if raw is None:
            return False
        parsed = parse_record_watermark(raw)
        if parsed is None:
            return False
        fingerprint, stored_revision, _, _ = parsed
        return fingerprint == links_fingerprint and stored_revision == revision

    def _fingerprint_from_watermark(
        self, source: SourceReference, *, revision: str
    ) -> str | None:
        raw = self._store.get_record_watermark(source)
        if raw is None:
            return None
        parsed = parse_record_watermark(raw)
        if parsed is None:
            return None
        fingerprint, stored_revision, _, _ = parsed
        if stored_revision != revision:
            return None
        return fingerprint

    def _emit(self, event: RelationshipChangeEvent) -> ReconcileCounters:
        if self._sink is None:
            return ReconcileCounters()
        try:
            self._sink.emit(event)
            return ReconcileCounters(sink_emitted=1)
        except Exception as error:  # noqa: BLE001 — sink must not block COMPLETED
            log_operation(
                logger,
                operation="change_event_sink",
                outcome="error",
                level=logging.ERROR,
                error_type=type(error).__name__,
                kind=event.kind,
            )
            return ReconcileCounters(sink_failed=1)
