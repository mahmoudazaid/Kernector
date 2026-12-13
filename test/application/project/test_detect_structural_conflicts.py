"""Structural conflict detection (#675)."""

from __future__ import annotations

from application.project.authorized_evidence import (
    AuthorizedEvidenceScope,
    ScopedArtifact,
    ScopedRelationship,
)
from application.project.detect_structural_conflicts import detect_structural_conflicts
from domain.artifact.models import ArtifactPart
from domain.project.conflicts import (
    DETECTION_STRUCTURAL,
    KIND_DUPLICATE_KEY,
    KIND_RELATIONSHIP_DISAGREEMENT,
    KIND_UNRESOLVED_REFERENCE,
)
from domain.project.context_outcomes import ContextOutcome
from domain.relationship.models import (
    FRESHNESS_CURRENT,
    FRESHNESS_REMOVED,
    FRESHNESS_STALE,
    ORIGIN_DETERMINISTIC,
    ORIGIN_PROVIDER_DECLARED,
)


def _artifact(
    source_id: str,
    *,
    keys: tuple[str, ...] = (),
    contexts: tuple[str, ...] = ("business",),
    revision: str = "r1",
    parts: tuple[ArtifactPart, ...] = (),
    diagnostic: str | None = None,
    referenced_operation_ids: tuple[str, ...] = (),
    source_type: str = "jira",
) -> ScopedArtifact:
    return ScopedArtifact(
        source_type=source_type,
        source_id=source_id,
        revision=revision,
        external_keys=keys,
        parts=parts,
        contexts=contexts,
        diagnostic=diagnostic,
        referenced_operation_ids=referenced_operation_ids,
    )


def test_duplicate_external_key() -> None:
    scope = AuthorizedEvidenceScope(
        artifacts=(
            _artifact("jira:A", keys=("PROJ-1",)),
            _artifact("jira:B", keys=("PROJ-1",)),
        ),
        relationships=(),
        context_outcomes={"business": ContextOutcome.AVAILABLE},
    )
    conflicts = detect_structural_conflicts(scope)
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict.kind == KIND_DUPLICATE_KEY
    assert conflict.detection == DETECTION_STRUCTURAL
    assert len(conflict.sides) == 2
    ids = {side.source_id for side in conflict.sides}
    assert ids == {"jira:A", "jira:B"}


def test_unresolved_reference_gated_on_available_contract() -> None:
    contract = _artifact(
        "drive:api",
        contexts=("api_contract",),
        source_type="google_drive",
        parts=(
            ArtifactPart(kind="operation", part_key="post:/orders", operation_id="cancelOrder"),
        ),
    )
    story = _artifact(
        "jira:PROJ-1",
        keys=("PROJ-1",),
        referenced_operation_ids=("missingOp",),
    )
    scope = AuthorizedEvidenceScope(
        artifacts=(contract, story),
        relationships=(),
        context_outcomes={
            "api_contract": ContextOutcome.AVAILABLE,
            "business": ContextOutcome.AVAILABLE,
        },
    )
    conflicts = detect_structural_conflicts(scope)
    assert any(c.kind == KIND_UNRESOLVED_REFERENCE for c in conflicts)
    unresolved = next(c for c in conflicts if c.kind == KIND_UNRESOLVED_REFERENCE)
    assert unresolved.detection == DETECTION_STRUCTURAL
    assert {side.source_id for side in unresolved.sides} == {"jira:PROJ-1", "drive:api"}


def test_unresolved_reference_not_emitted_when_contract_stale_only() -> None:
    contract = _artifact(
        "drive:api",
        contexts=("api_contract",),
        source_type="google_drive",
        parts=(
            ArtifactPart(kind="operation", part_key="post:/orders", operation_id="cancelOrder"),
        ),
    )
    story = _artifact(
        "jira:PROJ-1",
        referenced_operation_ids=("missingOp",),
    )
    scope = AuthorizedEvidenceScope(
        artifacts=(contract, story),
        relationships=(),
        context_outcomes={
            "api_contract": ContextOutcome.STALE_ONLY,
            "business": ContextOutcome.AVAILABLE,
        },
    )
    conflicts = detect_structural_conflicts(scope)
    assert all(c.kind != KIND_UNRESOLVED_REFERENCE for c in conflicts)


def test_unresolved_reference_not_emitted_for_unsupported_contract() -> None:
    contract = _artifact(
        "drive:broken",
        contexts=("api_contract",),
        source_type="google_drive",
        diagnostic="unsupported",
    )
    story = _artifact(
        "jira:PROJ-1",
        referenced_operation_ids=("missingOp",),
    )
    scope = AuthorizedEvidenceScope(
        artifacts=(contract, story),
        relationships=(),
        context_outcomes={
            "api_contract": ContextOutcome.UNSUPPORTED,
            "business": ContextOutcome.AVAILABLE,
        },
    )
    conflicts = detect_structural_conflicts(scope)
    assert conflicts == ()


def test_truncation_absence_is_not_unresolved_or_duplicate() -> None:
    """Incomplete graphs / never-fetched ops are not conflicts."""
    scope = AuthorizedEvidenceScope(
        artifacts=(_artifact("jira:PROJ-1", keys=("PROJ-1",)),),
        relationships=(),
        context_outcomes={
            "api_contract": ContextOutcome.NOT_ASSOCIATED,
            "business": ContextOutcome.AVAILABLE,
        },
    )
    assert detect_structural_conflicts(scope) == ()


def test_provider_removed_vs_deterministic_disagreement() -> None:
    removed = ScopedRelationship(
        relationship_id="rel-provider",
        origin=ORIGIN_PROVIDER_DECLARED,
        freshness=FRESHNESS_REMOVED,
        relation_type="related_to",
        subject_type="jira",
        subject_id="jira:PROJ-123",
        subject_revision="r1",
        object_type="jira",
        object_id="jira:PROJ-140",
        object_revision="r1",
        locator="jira-link",
    )
    deterministic = ScopedRelationship(
        relationship_id="rel-det",
        origin=ORIGIN_DETERMINISTIC,
        freshness=FRESHNESS_CURRENT,
        relation_type="related_to",
        subject_type="jira",
        subject_id="jira:PROJ-123",
        subject_revision="r1",
        object_type="jira",
        object_id="jira:PROJ-140",
        object_revision="r2",
        locator="test-tag",
    )
    scope = AuthorizedEvidenceScope(
        artifacts=(),
        relationships=(removed, deterministic),
        context_outcomes={},
    )
    conflicts = detect_structural_conflicts(scope)
    assert len(conflicts) == 1
    assert conflicts[0].kind == KIND_RELATIONSHIP_DISAGREEMENT
    assert conflicts[0].detection == DETECTION_STRUCTURAL
    assert len(conflicts[0].sides) == 2


def test_provider_orphan_stale_is_not_disagreement() -> None:
    stale = ScopedRelationship(
        relationship_id="rel-stale",
        origin=ORIGIN_PROVIDER_DECLARED,
        freshness=FRESHNESS_STALE,
        relation_type="related_to",
        subject_type="jira",
        subject_id="jira:PROJ-123",
        subject_revision="r1",
        object_type="jira",
        object_id="jira:PROJ-140",
        object_revision="r1",
        locator="jira-link",
    )
    deterministic = ScopedRelationship(
        relationship_id="rel-det",
        origin=ORIGIN_DETERMINISTIC,
        freshness=FRESHNESS_CURRENT,
        relation_type="related_to",
        subject_type="jira",
        subject_id="jira:PROJ-123",
        subject_revision="r1",
        object_type="jira",
        object_id="jira:PROJ-140",
        object_revision="r2",
        locator="test-tag",
    )
    scope = AuthorizedEvidenceScope(
        artifacts=(),
        relationships=(stale, deterministic),
        context_outcomes={},
    )
    assert detect_structural_conflicts(scope) == ()


def test_purpose_excluded_contract_blocks_unresolved() -> None:
    contract = _artifact(
        "drive:api",
        contexts=("api_contract",),
        source_type="google_drive",
        parts=(
            ArtifactPart(kind="operation", part_key="post:/orders", operation_id="cancelOrder"),
        ),
    )
    story = _artifact(
        "jira:PROJ-1",
        referenced_operation_ids=("missingOp",),
    )
    scope = AuthorizedEvidenceScope(
        artifacts=(contract, story),
        relationships=(),
        context_outcomes={
            "api_contract": ContextOutcome.EXCLUDED_BY_PURPOSE,
            "business": ContextOutcome.AVAILABLE,
        },
        purpose_excluded_contexts=frozenset({"api_contract"}),
    )
    assert detect_structural_conflicts(scope) == ()
