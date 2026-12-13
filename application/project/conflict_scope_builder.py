"""Build AuthorizedEvidenceScope during context assembly (#675)."""

from __future__ import annotations

from collections.abc import Mapping

from application.project.authorized_evidence import (
    AuthorizedEvidenceScope,
    ScopedArtifact,
    ScopedRelationship,
)
from application.relationship.list import RelationshipView
from domain.artifact.models import ArtifactDescriptor
from domain.project.context_outcomes import ContextOutcome, ContextStatusEntry
from domain.project.selection_policy import ContextSelectionPolicy
from domain.relationship.models import (
    FRESHNESS_CURRENT,
    FRESHNESS_REMOVED,
    ORIGIN_DETERMINISTIC,
    ORIGIN_PROVIDER_DECLARED,
)


class ConflictScopeBuilder:
    """Accumulate authorized artifacts and relationship edges for detection."""

    def __init__(self) -> None:
        self._artifacts: dict[tuple[str, str, str], ScopedArtifact] = {}
        self._relationships: dict[str, ScopedRelationship] = {}

    def add_descriptor(self, descriptor: ArtifactDescriptor) -> None:
        """Record a current project-visible descriptor."""
        contexts = tuple(assignment.context for assignment in descriptor.contexts)
        # Operation-bearing descriptors declare contract ops; they are not references.
        declares = any(part.operation_id for part in descriptor.parts)
        referenced = ()
        if not declares:
            referenced = tuple(
                part.operation_id
                for part in descriptor.parts
                if part.operation_id
            )
        scoped = ScopedArtifact(
            source_type=descriptor.reference.source_type,
            source_id=descriptor.reference.source_id,
            revision=descriptor.revision,
            external_keys=descriptor.external_keys,
            parts=descriptor.parts,
            contexts=contexts,
            diagnostic=descriptor.diagnostic,
            referenced_operation_ids=referenced,
        )
        key = (scoped.source_type, scoped.source_id, scoped.revision)
        self._artifacts[key] = scoped

    def add_relationship_view(self, view: RelationshipView) -> None:
        """Keep provider-removed and current-deterministic edges for disagreement."""
        if view.origin == ORIGIN_PROVIDER_DECLARED and view.freshness == FRESHNESS_REMOVED:
            self._store_view(view)
            return
        if view.origin == ORIGIN_DETERMINISTIC and view.freshness == FRESHNESS_CURRENT:
            self._store_view(view)

    def _store_view(self, view: RelationshipView) -> None:
        subject = view.subject
        obj = view.object
        if (
            subject.source_type is None
            or subject.source_id is None
            or obj.source_type is None
            or obj.source_id is None
        ):
            return
        evidence = view.evidence[0] if view.evidence else None
        locator = (
            evidence.locator
            if evidence is not None and evidence.locator
            else view.relationship_id
        )
        subject_revision = (
            evidence.revision
            if evidence is not None and evidence.source_id == subject.source_id
            else "unknown"
        )
        object_revision = (
            evidence.revision
            if evidence is not None and evidence.source_id == obj.source_id
            else "unknown"
        )
        # Prefer endpoint-stable revisions when evidence doesn't match.
        if subject_revision == "unknown":
            subject_revision = "r0"
        if object_revision == "unknown":
            object_revision = "r0"
        self._relationships[view.relationship_id] = ScopedRelationship(
            relationship_id=view.relationship_id,
            origin=view.origin,
            freshness=view.freshness,
            relation_type=view.canonical_relation_type or view.relation_type,
            subject_type=subject.source_type,
            subject_id=subject.source_id,
            subject_revision=subject_revision,
            object_type=obj.source_type,
            object_id=obj.source_id,
            object_revision=object_revision,
            locator=locator,
        )

    def build(
        self,
        *,
        context_status: Mapping[str, ContextStatusEntry],
        policy: ContextSelectionPolicy | None,
    ) -> AuthorizedEvidenceScope:
        purpose_excluded = frozenset()
        if policy is not None:
            purpose_excluded = frozenset(
                context
                for context, budget in policy.contexts.items()
                if not budget.evidence_roles
            )
        outcomes = {
            context: entry.status for context, entry in context_status.items()
        }
        return AuthorizedEvidenceScope(
            artifacts=tuple(
                self._artifacts[key] for key in sorted(self._artifacts)
            ),
            relationships=tuple(
                self._relationships[key] for key in sorted(self._relationships)
            ),
            context_outcomes=outcomes,
            purpose_excluded_contexts=purpose_excluded,
        )
