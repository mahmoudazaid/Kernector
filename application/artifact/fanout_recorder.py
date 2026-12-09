"""Fan-out RelationshipRecorder over ordered child recorders (#375)."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from application.artifact.sync import RelationshipRecorder
from application.observability import log_operation
from domain.artifact.models import ArtifactDescriptor
from domain.knowledge import SourceDocument, SourceReference

logger = logging.getLogger(__name__)


class FanOutRelationshipRecorder:
    """Run multiple relationship recorders independently per artifact."""

    def __init__(self, recorders: Sequence[RelationshipRecorder]) -> None:
        self._recorders = tuple(recorders)

    def supports(self, reference: SourceReference) -> bool:
        return any(child.supports(reference) for child in self._recorders)

    def needs_record(self, source: SourceDocument, *, revision: str) -> bool:
        return any(
            child.supports(source.reference)
            and child.needs_record(source, revision=revision)
            for child in self._recorders
        )

    def needs_retry(
        self,
        reference: SourceReference,
        *,
        revision: str,
        links_fingerprint: str | None = None,
    ) -> bool:
        return any(
            child.supports(reference)
            and child.needs_retry(
                reference,
                revision=revision,
                links_fingerprint=links_fingerprint,
            )
            for child in self._recorders
        )

    def missing_watermark(self, reference: SourceReference) -> bool:
        return any(
            child.supports(reference) and child.missing_watermark(reference)
            for child in self._recorders
        )

    def clear_watermark(self, reference: SourceReference) -> None:
        for child in self._recorders:
            child.clear_watermark(reference)

    def invalidate_catalogue(self) -> None:
        """Forward catalogue-cache invalidation to children that support it."""
        for child in self._recorders:
            invalidate = getattr(child, "invalidate_catalogue", None)
            if callable(invalidate):
                invalidate()

    def apply_catalogue_upsert(self, descriptor: ArtifactDescriptor) -> None:
        """Forward incremental catalogue upserts to children that support them."""
        for child in self._recorders:
            apply = getattr(child, "apply_catalogue_upsert", None)
            if callable(apply):
                apply(descriptor)

    def apply_catalogue_remove(self, reference: SourceReference) -> None:
        """Forward incremental catalogue removals to children that support them."""
        for child in self._recorders:
            apply = getattr(child, "apply_catalogue_remove", None)
            if callable(apply):
                apply(reference)

    def resolve_arriving(self, source: SourceDocument) -> None:
        for child in self._recorders:
            if not child.supports(source.reference):
                continue
            try:
                child.resolve_arriving(source)
            except Exception as error:
                log_operation(
                    logger,
                    operation="fanout_resolve_arriving",
                    outcome="error",
                    level=logging.ERROR,
                    error_type=type(error).__name__,
                    child=type(child).__name__,
                    source_id=source.reference.source_id,
                    source_type=source.reference.source_type,
                )

    def execute(self, source: SourceDocument, *, revision: str) -> frozenset[str] | None:
        """Run children; union provider keep-sets when any child returns one.

        Partial FanOut: a failed child does not drop a successful sibling's
        keep-set. ``None`` means no provider keep-set was produced (no orphan
        close). An empty frozenset means provider Record succeeded with no
        surviving links.
        """
        return self._execute_children(source, revision=revision, provider_only=False)

    def execute_provider_record(
        self, source: SourceDocument, *, revision: str
    ) -> frozenset[str] | None:
        """Run provider Record children only (skip Match on metadata stubs)."""
        return self._execute_children(source, revision=revision, provider_only=True)

    def _execute_children(
        self,
        source: SourceDocument,
        *,
        revision: str,
        provider_only: bool,
    ) -> frozenset[str] | None:
        keep: set[str] = set()
        saw_keep = False
        for child in self._recorders:
            if not child.supports(source.reference):
                continue
            if provider_only and not getattr(
                child, "records_provider_declared", False
            ):
                continue
            try:
                if child.needs_record(source, revision=revision):
                    result = child.execute(source, revision=revision)
                    if isinstance(result, frozenset):
                        keep.update(result)
                        saw_keep = True
                else:
                    child.resolve_arriving(source)
            except Exception as error:
                # Failed child keeps its watermark unchanged for retry.
                log_operation(
                    logger,
                    operation="fanout_execute",
                    outcome="error",
                    level=logging.ERROR,
                    error_type=type(error).__name__,
                    child=type(child).__name__,
                    source_id=source.reference.source_id,
                    source_type=source.reference.source_type,
                )
        return frozenset(keep) if saw_keep else None
