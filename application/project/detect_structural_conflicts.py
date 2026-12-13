"""Deterministic structural conflict detection (#675 / ADR 0011 §10.4)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from application.project.authorized_evidence import (
    AuthorizedEvidenceScope,
    ScopedArtifact,
    ScopedRelationship,
    authoritative_contract_artifacts,
    contract_is_authoritative,
    current_contract_operation_ids,
)
from domain.project.conflicts import (
    DETECTION_STRUCTURAL,
    KIND_DUPLICATE_KEY,
    KIND_RELATIONSHIP_DISAGREEMENT,
    KIND_UNRESOLVED_REFERENCE,
    Conflict,
    ConflictSide,
    dedupe_conflicts,
)
from domain.relationship.models import (
    FRESHNESS_CURRENT,
    FRESHNESS_REMOVED,
    ORIGIN_DETERMINISTIC,
    ORIGIN_PROVIDER_DECLARED,
)


def detect_structural_conflicts(
    scope: AuthorizedEvidenceScope,
) -> tuple[Conflict, ...]:
    """Return structural conflicts for *scope*; never ranks or drops sides."""
    conflicts: list[Conflict] = []
    conflicts.extend(_duplicate_key_conflicts(scope.artifacts))
    conflicts.extend(_unresolved_reference_conflicts(scope))
    conflicts.extend(_relationship_disagreement_conflicts(scope.relationships))
    return dedupe_conflicts(tuple(conflicts))


def _side_from_artifact(artifact: ScopedArtifact, locator: str) -> ConflictSide:
    return ConflictSide(
        source_type=artifact.source_type,
        source_id=artifact.source_id,
        revision=artifact.revision,
        locator=locator,
    )


def _duplicate_key_conflicts(
    artifacts: Sequence[ScopedArtifact],
) -> list[Conflict]:
    by_key: dict[str, list[ScopedArtifact]] = defaultdict(list)
    by_operation: dict[str, list[ScopedArtifact]] = defaultdict(list)
    for artifact in artifacts:
        if artifact.diagnostic == "unsupported":
            continue
        for key in artifact.external_keys:
            by_key[key].append(artifact)
        for part in artifact.parts:
            if part.operation_id:
                by_operation[part.operation_id].append(artifact)

    conflicts: list[Conflict] = []
    for key, group in sorted(by_key.items()):
        unique = _unique_artifacts(group)
        if len(unique) < 2:
            continue
        sides = tuple(
            _side_from_artifact(item, locator=f"external_key:{key}")
            for item in unique
        )
        conflicts.append(
            Conflict(
                kind=KIND_DUPLICATE_KEY,
                detection=DETECTION_STRUCTURAL,
                sides=sides,
            )
        )
    for operation_id, group in sorted(by_operation.items()):
        unique = _unique_artifacts(group)
        if len(unique) < 2:
            continue
        # Avoid duplicating the same multi-artifact set already reported via keys.
        fingerprint_sides = frozenset(
            (item.source_type, item.source_id, item.revision) for item in unique
        )
        if any(
            conflict.kind == KIND_DUPLICATE_KEY
            and frozenset(side.identity_key() for side in conflict.sides)
            == fingerprint_sides
            for conflict in conflicts
        ):
            continue
        sides = tuple(
            _side_from_artifact(item, locator=f"operation_id:{operation_id}")
            for item in unique
        )
        conflicts.append(
            Conflict(
                kind=KIND_DUPLICATE_KEY,
                detection=DETECTION_STRUCTURAL,
                sides=sides,
            )
        )
    return conflicts


def _unique_artifacts(group: Sequence[ScopedArtifact]) -> list[ScopedArtifact]:
    seen: set[tuple[str, str, str]] = set()
    unique: list[ScopedArtifact] = []
    for artifact in sorted(
        group, key=lambda item: (item.source_type, item.source_id, item.revision)
    ):
        key = (artifact.source_type, artifact.source_id, artifact.revision)
        if key in seen:
            continue
        seen.add(key)
        unique.append(artifact)
    return unique


def _unresolved_reference_conflicts(
    scope: AuthorizedEvidenceScope,
) -> list[Conflict]:
    if not contract_is_authoritative(scope):
        return []
    declared = current_contract_operation_ids(scope)
    contract_artifacts = authoritative_contract_artifacts(scope)
    if not contract_artifacts:
        return []

    conflicts: list[Conflict] = []
    for artifact in scope.artifacts:
        if artifact.declares_operations():
            continue
        if any(
            context in scope.purpose_excluded_contexts for context in artifact.contexts
        ):
            continue
        for operation_id in artifact.referenced_operation_ids:
            if operation_id in declared:
                continue
            # Cite the referencing artifact and each current contract that lacks it.
            sides = [
                _side_from_artifact(
                    artifact, locator=f"reference:{operation_id}"
                )
            ]
            for contract in contract_artifacts:
                sides.append(
                    _side_from_artifact(
                        contract, locator=f"missing_operation:{operation_id}"
                    )
                )
            if len(sides) < 2:
                continue
            conflicts.append(
                Conflict(
                    kind=KIND_UNRESOLVED_REFERENCE,
                    detection=DETECTION_STRUCTURAL,
                    sides=tuple(sides),
                )
            )
    return conflicts


def _endpoint_pair(edge: ScopedRelationship) -> frozenset[tuple[str, str]]:
    return frozenset(
        {
            (edge.subject_type, edge.subject_id),
            (edge.object_type, edge.object_id),
        }
    )


def _relationship_disagreement_conflicts(
    relationships: Sequence[ScopedRelationship],
) -> list[Conflict]:
    removed_provider = [
        edge
        for edge in relationships
        if edge.origin == ORIGIN_PROVIDER_DECLARED
        and edge.freshness == FRESHNESS_REMOVED
    ]
    current_deterministic = [
        edge
        for edge in relationships
        if edge.origin == ORIGIN_DETERMINISTIC
        and edge.freshness == FRESHNESS_CURRENT
    ]
    conflicts: list[Conflict] = []
    for removed in removed_provider:
        removed_pair = _endpoint_pair(removed)
        for deterministic in current_deterministic:
            if _endpoint_pair(deterministic) != removed_pair:
                continue
            conflicts.append(
                Conflict(
                    kind=KIND_RELATIONSHIP_DISAGREEMENT,
                    detection=DETECTION_STRUCTURAL,
                    sides=(
                        ConflictSide(
                            source_type=removed.subject_type,
                            source_id=removed.subject_id,
                            revision=removed.subject_revision,
                            locator=f"provider_removed:{removed.locator}",
                        ),
                        ConflictSide(
                            source_type=deterministic.object_type,
                            source_id=deterministic.object_id,
                            revision=deterministic.object_revision,
                            locator=f"deterministic:{deterministic.locator}",
                        ),
                    ),
                )
            )
    return conflicts
