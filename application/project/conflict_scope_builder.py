"""Build AuthorizedEvidenceScope during context assembly (#675)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from application.project.authorized_evidence import (
    AuthorizedEvidenceScope,
    ScopedArtifact,
    ScopedRelationship,
)
from application.relationship.list import RelationshipView
from domain.artifact.models import ArtifactDescriptor
from domain.project.context_outcomes import ContextStatusEntry
from domain.project.selection_policy import ContextSelectionPolicy
from domain.relationship.models import (
    FRESHNESS_CURRENT,
    FRESHNESS_REMOVED,
    FRESHNESS_STALE,
    ORIGIN_DETERMINISTIC,
    ORIGIN_PROVIDER_DECLARED,
    VERIFICATION_REJECTED,
)


class ConflictScopeBuilder:
    """Accumulate authorized artifacts and relationship edges for detection."""

    def __init__(self) -> None:
        self._artifacts: dict[tuple[str, str, str], ScopedArtifact] = {}
        self._relationships: dict[str, ScopedRelationship] = {}
        self._referenced: dict[tuple[str, str, str], set[str]] = {}

    def add_descriptor(
        self,
        descriptor: ArtifactDescriptor,
        *,
        referenced_operation_ids: Sequence[str] = (),
    ) -> None:
        """Record a current, purpose-eligible descriptor."""
        contexts = tuple(assignment.context for assignment in descriptor.contexts)
        declares = any(part.operation_id for part in descriptor.parts)
        key = (
            descriptor.reference.source_type,
            descriptor.reference.source_id,
            descriptor.revision,
        )
        existing_refs = self._referenced.get(key, set())
        if not declares:
            existing_refs.update(
                op_id for op_id in referenced_operation_ids if op_id
            )
            self._referenced[key] = existing_refs
        scoped = ScopedArtifact(
            source_type=descriptor.reference.source_type,
            source_id=descriptor.reference.source_id,
            revision=descriptor.revision,
            external_keys=descriptor.external_keys,
            parts=descriptor.parts,
            contexts=contexts,
            diagnostic=descriptor.diagnostic,
            referenced_operation_ids=tuple(sorted(existing_refs)),
        )
        self._artifacts[key] = scoped

    def add_referenced_operation(
        self,
        *,
        source_type: str,
        source_id: str,
        revision: str,
        operation_id: str,
    ) -> None:
        """Attach an unresolved operation mention to a scoped artifact."""
        if not operation_id:
            return
        key = (source_type, source_id, revision)
        refs = self._referenced.setdefault(key, set())
        refs.add(operation_id)
        existing = self._artifacts.get(key)
        if existing is not None and not existing.declares_operations():
            self._artifacts[key] = ScopedArtifact(
                source_type=existing.source_type,
                source_id=existing.source_id,
                revision=existing.revision,
                external_keys=existing.external_keys,
                parts=existing.parts,
                contexts=existing.contexts,
                diagnostic=existing.diagnostic,
                referenced_operation_ids=tuple(sorted(refs)),
            )

    def add_relationship_view(self, view: RelationshipView) -> None:
        """Record disagreement edges and unresolved-operation references."""
        # Rejected edges are never evidence (ADR 0011 §7).
        if view.verification == VERIFICATION_REJECTED:
            return
        self._stamp_unresolved_reference(view)
        # Provider loss: removed, or stale with no live evidence (orphan).
        # Stale edges that still carry live evidence (e.g. restored upstream
        # awaiting reconfirmation) are not a disagreement side.
        provider_lost = (
            view.origin == ORIGIN_PROVIDER_DECLARED
            and view.freshness in {FRESHNESS_REMOVED, FRESHNESS_STALE}
            and not view.evidence
        )
        det_current = (
            view.origin == ORIGIN_DETERMINISTIC
            and view.freshness == FRESHNESS_CURRENT
        )
        if not provider_lost and not det_current:
            return
        self._store_view(view)

    def _stamp_unresolved_reference(self, view: RelationshipView) -> None:
        """Persist UnresolvedKey operation mentions onto the subject artifact."""
        if view.object.kind != "unresolved" or not view.object.key:
            return
        # Match the bundle: only current, non-rejected mentions stamp conflicts.
        if view.verification == VERIFICATION_REJECTED:
            return
        if view.freshness != FRESHNESS_CURRENT:
            return
        subject = view.subject
        if subject.source_type is None or subject.source_id is None:
            return
        evidence = view.evidence[0] if view.evidence else None
        if evidence is None and view.last_evidence:
            evidence = view.last_evidence[0]
        if evidence is None:
            return
        if not evidence.revision or evidence.revision.startswith("invalidated"):
            return
        # Prefer the subject document's own revision when evidence is on subject.
        revision = evidence.revision
        if (
            evidence.source_type == subject.source_type
            and evidence.source_id == subject.source_id
        ):
            revision = evidence.revision
        self.add_referenced_operation(
            source_type=subject.source_type,
            source_id=subject.source_id,
            revision=revision,
            operation_id=view.object.key,
        )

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
        if evidence is None and view.last_evidence:
            evidence = view.last_evidence[0]
        if evidence is None:
            # Cannot cite a real source/revision/locator (ADR 0011 §10.4).
            return
        if not evidence.revision or evidence.revision.startswith("invalidated"):
            return
        self._relationships[view.relationship_id] = ScopedRelationship(
            relationship_id=view.relationship_id,
            origin=view.origin,
            freshness=view.freshness,
            relation_type=view.canonical_relation_type or view.relation_type,
            subject_type=subject.source_type,
            subject_id=subject.source_id,
            object_type=obj.source_type,
            object_id=obj.source_id,
            evidence_source_type=evidence.source_type,
            evidence_source_id=evidence.source_id,
            evidence_revision=evidence.revision,
            evidence_locator=evidence.locator or view.relationship_id,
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
        # Re-apply referenced ops collected after descriptors were first added.
        artifacts: list[ScopedArtifact] = []
        for key in sorted(self._artifacts):
            artifact = self._artifacts[key]
            refs = self._referenced.get(key, set())
            if refs and not artifact.declares_operations():
                artifact = ScopedArtifact(
                    source_type=artifact.source_type,
                    source_id=artifact.source_id,
                    revision=artifact.revision,
                    external_keys=artifact.external_keys,
                    parts=artifact.parts,
                    contexts=artifact.contexts,
                    diagnostic=artifact.diagnostic,
                    referenced_operation_ids=tuple(sorted(refs)),
                )
            artifacts.append(artifact)
        return AuthorizedEvidenceScope(
            artifacts=tuple(artifacts),
            relationships=tuple(
                self._relationships[key] for key in sorted(self._relationships)
            ),
            context_outcomes=outcomes,
            purpose_excluded_contexts=purpose_excluded,
        )
