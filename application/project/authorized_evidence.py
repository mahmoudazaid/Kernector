"""Authorized evidence view for structural conflict detection (#675)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from domain.artifact.models import ArtifactPart
from domain.project.context_outcomes import ContextOutcome
from domain.relationship.api_paths import normalize_method_path


@dataclass(frozen=True, slots=True)
class ScopedArtifact:
    """Current, project-visible artifact in the authorized evidence scope."""

    source_type: str
    source_id: str
    revision: str
    external_keys: tuple[str, ...]
    parts: tuple[ArtifactPart, ...]
    contexts: tuple[str, ...]
    diagnostic: str | None = None
    referenced_operation_ids: tuple[str, ...] = ()
    lookup_only_keys: tuple[str, ...] = ()

    def declares_operations(self) -> bool:
        """True when this artifact publishes operation parts (contract body)."""
        return any(part.operation_id for part in self.parts)


@dataclass(frozen=True, slots=True)
class ScopedRelationship:
    """Relationship edge retained for structural disagreement detection.

    Sides cite the **evidence document** (ADR 0011 §10.4), not invented
    endpoint revisions. Endpoint fields are used only for pair matching.
    """

    relationship_id: str
    origin: str
    freshness: str
    relation_type: str
    subject_type: str
    subject_id: str
    object_type: str
    object_id: str
    evidence_source_type: str
    evidence_source_id: str
    evidence_revision: str
    evidence_locator: str


@dataclass(frozen=True, slots=True)
class AuthorizedEvidenceScope:
    """Evidence eligible for structural conflicts (not budget-truncated)."""

    artifacts: tuple[ScopedArtifact, ...]
    relationships: tuple[ScopedRelationship, ...]
    context_outcomes: Mapping[str, ContextOutcome]
    purpose_excluded_contexts: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(self, "artifacts", tuple(self.artifacts))
        object.__setattr__(self, "relationships", tuple(self.relationships))
        object.__setattr__(
            self,
            "purpose_excluded_contexts",
            frozenset(self.purpose_excluded_contexts),
        )


def _context_usable(
    artifact: ScopedArtifact,
    scope: AuthorizedEvidenceScope,
) -> bool:
    """True when at least one of the artifact's contexts is available and in claim scope."""
    for context in artifact.contexts:
        if context in scope.purpose_excluded_contexts:
            continue
        if scope.context_outcomes.get(context) is ContextOutcome.AVAILABLE:
            return True
    return False


def artifact_in_purpose_scope(
    artifact: ScopedArtifact,
    scope: AuthorizedEvidenceScope,
) -> bool:
    """True when the artifact is not solely purpose-excluded."""
    if not artifact.contexts:
        return True
    return any(
        context not in scope.purpose_excluded_contexts
        for context in artifact.contexts
    )


def authoritative_contract_artifacts(
    scope: AuthorizedEvidenceScope,
) -> tuple[ScopedArtifact, ...]:
    """Current operation-declaring artifacts usable for unresolved_reference gating."""
    return tuple(
        artifact
        for artifact in scope.artifacts
        if artifact.declares_operations()
        and artifact.diagnostic != "unsupported"
        and _context_usable(artifact, scope)
    )


def contract_is_authoritative(scope: AuthorizedEvidenceScope) -> bool:
    """True when usable current contract evidence may gate unresolved_reference."""
    return bool(authoritative_contract_artifacts(scope))


def current_contract_operation_ids(scope: AuthorizedEvidenceScope) -> frozenset[str]:
    """Operation identities declared by authoritative contract artifacts.

    Includes operation ids and normalized METHOD /path forms so unresolved
    mentions recorded as either shape can be matched.
    """
    ops: set[str] = set()
    for artifact in authoritative_contract_artifacts(scope):
        for part in artifact.parts:
            if part.operation_id:
                ops.add(part.operation_id)
            if part.part_key:
                ops.add(part.part_key)
                if " " in part.part_key:
                    method, _, path = part.part_key.partition(" ")
                    ops.add(normalize_method_path(method, path))
    return frozenset(ops)
