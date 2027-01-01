"""Deterministic structural conflict detection (#675 / ADR 0011 §10.4)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from application.project.authorized_evidence import (
    AuthorizedEvidenceScope,
    ScopedArtifact,
    ScopedRelationship,
    artifact_in_purpose_scope,
    authoritative_contract_artifacts,
    contract_is_authoritative,
    current_contract_operation_ids,
)
from domain.knowledge import SourceType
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
    FRESHNESS_STALE,
    ORIGIN_DETERMINISTIC,
    ORIGIN_PROVIDER_DECLARED,
)


def detect_structural_conflicts(
    scope: AuthorizedEvidenceScope,
) -> tuple[Conflict, ...]:
    """Return structural conflicts for *scope*; never ranks or drops sides."""
    conflicts: list[Conflict] = []
    conflicts.extend(_duplicate_key_conflicts(scope))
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


def _side_from_evidence(edge: ScopedRelationship, *, kind_prefix: str) -> ConflictSide:
    return ConflictSide(
        source_type=edge.evidence_source_type,
        source_id=edge.evidence_source_id,
        revision=edge.evidence_revision,
        locator=f"{kind_prefix}:{edge.evidence_locator}",
    )


def _github_file_lookup_aliases(artifact: ScopedArtifact) -> frozenset[str]:
    """Return GitHub file lookup aliases that are not uniqueness claims.

    Path, distinct basename, and ``owner/repo:path`` stay in ``external_keys``
    for exact lookup. Duplicate current anchors still apply to issue keys,
    Jira keys, OpenAPI operation ids, and ``METHOD /path`` claims.

    Args:
        artifact (ScopedArtifact): Authorized evidence row.

    Returns:
        frozenset[str]: File identity aliases, or empty when the row is not a
        GitHub file source.
    """
    if artifact.source_type != SourceType.GITHUB:
        return frozenset()
    source_id = artifact.source_id
    separator = source_id.find(":")
    if separator <= 0:
        return frozenset()
    repository = source_id[:separator]
    path = source_id[separator + 1 :]
    if "/" not in repository or not path:
        return frozenset()
    aliases = {source_id, path}
    basename = path.rsplit("/", 1)[-1]
    if basename:
        aliases.add(basename)
    return frozenset(aliases)


def _duplicate_key_conflicts(
    scope: AuthorizedEvidenceScope,
) -> list[Conflict]:
    artifacts = [
        artifact
        for artifact in scope.artifacts
        if artifact.diagnostic != "unsupported"
        and artifact_in_purpose_scope(artifact, scope)
    ]
    by_key: dict[str, list[ScopedArtifact]] = defaultdict(list)
    by_operation: dict[str, list[ScopedArtifact]] = defaultdict(list)
    for artifact in artifacts:
        aliases = _github_file_lookup_aliases(artifact)
        for key in artifact.external_keys:
            if key in aliases:
                continue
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


def _endpoint_key(source_type: str, source_id: str) -> tuple[str, str]:
    return (source_type, source_id)


def _relationship_disagreement_conflicts(
    relationships: Sequence[ScopedRelationship],
) -> list[Conflict]:
    """Provider loss (removed or provider_orphan→stale) vs current deterministic.

    Matches direct same-endpoint pairs and bridge claims where a deterministic
    subject links both ends of a provider edge (for example a robot file that
    tags both Jira issues while the Jira link went stale).
    """
    provider_lost = [
        edge
        for edge in relationships
        if edge.origin == ORIGIN_PROVIDER_DECLARED
        and edge.freshness in {FRESHNESS_REMOVED, FRESHNESS_STALE}
    ]
    current_deterministic = [
        edge
        for edge in relationships
        if edge.origin == ORIGIN_DETERMINISTIC
        and edge.freshness == FRESHNESS_CURRENT
    ]
    # subject → objects reached by current deterministic edges
    det_objects_by_subject: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(
        set
    )
    det_by_pair: dict[frozenset[tuple[str, str]], list[ScopedRelationship]] = (
        defaultdict(list)
    )
    for edge in current_deterministic:
        subject = _endpoint_key(edge.subject_type, edge.subject_id)
        obj = _endpoint_key(edge.object_type, edge.object_id)
        det_objects_by_subject[subject].add(obj)
        det_by_pair[_endpoint_pair(edge)].append(edge)

    conflicts: list[Conflict] = []
    seen_pairs: set[tuple[str, str]] = set()
    for removed in provider_lost:
        removed_pair = _endpoint_pair(removed)
        matching_det: ScopedRelationship | None = None
        direct = det_by_pair.get(removed_pair)
        if direct:
            matching_det = direct[0]
        else:
            ends = list(removed_pair)
            if len(ends) == 2:
                a, b = ends[0], ends[1]
                for subject, objects in det_objects_by_subject.items():
                    if a in objects and b in objects:
                        # Prefer an edge that cites one of the ends.
                        for edge in current_deterministic:
                            sub = _endpoint_key(edge.subject_type, edge.subject_id)
                            obj = _endpoint_key(edge.object_type, edge.object_id)
                            if sub == subject and obj in {a, b}:
                                matching_det = edge
                                break
                    if matching_det is not None:
                        break
        if matching_det is None:
            continue
        pair_key = (
            removed.relationship_id,
            matching_det.relationship_id,
        )
        if pair_key in seen_pairs:
            continue
        seen_pairs.add(pair_key)
        prefix = (
            "provider_removed"
            if removed.freshness == FRESHNESS_REMOVED
            else "provider_stale"
        )
        conflicts.append(
            Conflict(
                kind=KIND_RELATIONSHIP_DISAGREEMENT,
                detection=DETECTION_STRUCTURAL,
                sides=(
                    _side_from_evidence(removed, kind_prefix=prefix),
                    _side_from_evidence(
                        matching_det, kind_prefix="deterministic"
                    ),
                ),
            )
        )
    return conflicts
