"""Structural conflict detection (#675)."""

from __future__ import annotations

from application.project.authorized_evidence import (
    AuthorizedEvidenceScope,
    ScopedArtifact,
    ScopedRelationship,
)
from application.project.detect_structural_conflicts import detect_structural_conflicts
from domain.artifact.models import ArtifactPart
from domain.knowledge import SourceType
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
    lookup_only_keys: tuple[str, ...] = (),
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
        lookup_only_keys=lookup_only_keys,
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


def test_shared_github_basename_is_not_duplicate_key() -> None:
    scope = AuthorizedEvidenceScope(
        artifacts=(
            _artifact(
                "acme/shopnova:billing/__init__.py",
                keys=(
                    "billing/__init__.py",
                    "__init__.py",
                    "acme/shopnova:billing/__init__.py",
                ),
                lookup_only_keys=(
                    "billing/__init__.py",
                    "__init__.py",
                    "acme/shopnova:billing/__init__.py",
                ),
                source_type=SourceType.GITHUB,
            ),
            _artifact(
                "acme/shopnova:orders/__init__.py",
                keys=(
                    "orders/__init__.py",
                    "__init__.py",
                    "acme/shopnova:orders/__init__.py",
                ),
                lookup_only_keys=(
                    "orders/__init__.py",
                    "__init__.py",
                    "acme/shopnova:orders/__init__.py",
                ),
                source_type=SourceType.GITHUB,
            ),
        ),
        relationships=(),
        context_outcomes={"business": ContextOutcome.AVAILABLE},
    )
    assert detect_structural_conflicts(scope) == ()


def test_same_github_path_across_repos_is_not_duplicate_key() -> None:
    scope = AuthorizedEvidenceScope(
        artifacts=(
            _artifact(
                "acme/alpha:README.md",
                keys=("README.md", "acme/alpha:README.md"),
                lookup_only_keys=("README.md", "acme/alpha:README.md"),
                source_type=SourceType.GITHUB,
            ),
            _artifact(
                "acme/beta:README.md",
                keys=("README.md", "acme/beta:README.md"),
                lookup_only_keys=("README.md", "acme/beta:README.md"),
                source_type=SourceType.GITHUB,
            ),
        ),
        relationships=(),
        context_outcomes={"business": ContextOutcome.AVAILABLE},
    )
    assert detect_structural_conflicts(scope) == ()


def test_shared_lookup_only_basename_is_not_duplicate_key() -> None:
    scope = AuthorizedEvidenceScope(
        artifacts=(
            _artifact(
                "jira:alpha",
                keys=("README.md",),
                lookup_only_keys=("README.md",),
                source_type="jira",
            ),
            _artifact(
                "jira:beta",
                keys=("README.md",),
                lookup_only_keys=("README.md",),
                source_type="jira",
            ),
        ),
        relationships=(),
        context_outcomes={"business": ContextOutcome.AVAILABLE},
    )
    assert detect_structural_conflicts(scope) == ()


def test_duplicate_github_issue_key_still_conflicts() -> None:
    scope = AuthorizedEvidenceScope(
        artifacts=(
            _artifact(
                "issue:node-1",
                keys=("acme/shopnova#42",),
                source_type=SourceType.GITHUB,
            ),
            _artifact(
                "issue:node-2",
                keys=("acme/shopnova#42",),
                source_type=SourceType.GITHUB,
            ),
        ),
        relationships=(),
        context_outcomes={"business": ContextOutcome.AVAILABLE},
    )
    conflicts = detect_structural_conflicts(scope)
    assert len(conflicts) == 1
    assert conflicts[0].kind == KIND_DUPLICATE_KEY
    ids = {side.source_id for side in conflicts[0].sides}
    assert ids == {"issue:node-1", "issue:node-2"}


def test_duplicate_openapi_operation_id_still_conflicts() -> None:
    first = _artifact(
        "acme/shopnova:services/orders/openapi.yaml",
        keys=(
            "cancelOrder",
            "POST /orders/{id}/cancel",
            "services/orders/openapi.yaml",
            "openapi.yaml",
            "acme/shopnova:services/orders/openapi.yaml",
        ),
        parts=(
            ArtifactPart(
                kind="operation",
                part_key="post:/orders/{id}/cancel",
                operation_id="cancelOrder",
            ),
        ),
        lookup_only_keys=(
            "services/orders/openapi.yaml",
            "openapi.yaml",
            "acme/shopnova:services/orders/openapi.yaml",
        ),
        source_type=SourceType.GITHUB,
    )
    second = _artifact(
        "acme/shopnova:services/billing/openapi.yaml",
        keys=(
            "cancelOrder",
            "POST /invoices/{id}/cancel",
            "services/billing/openapi.yaml",
            "openapi.yaml",
            "acme/shopnova:services/billing/openapi.yaml",
        ),
        parts=(
            ArtifactPart(
                kind="operation",
                part_key="post:/invoices/{id}/cancel",
                operation_id="cancelOrder",
            ),
        ),
        lookup_only_keys=(
            "services/billing/openapi.yaml",
            "openapi.yaml",
            "acme/shopnova:services/billing/openapi.yaml",
        ),
        source_type=SourceType.GITHUB,
    )
    scope = AuthorizedEvidenceScope(
        artifacts=(first, second),
        relationships=(),
        context_outcomes={"business": ContextOutcome.AVAILABLE},
    )
    conflicts = detect_structural_conflicts(scope)
    duplicate = [c for c in conflicts if c.kind == KIND_DUPLICATE_KEY]
    assert duplicate
    locators = {side.locator for conflict in duplicate for side in conflict.sides}
    assert "external_key:cancelOrder" in locators or any(
        locator.startswith("operation_id:cancelOrder") for locator in locators
    )
    assert "external_key:openapi.yaml" not in locators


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


def _edge(
    *,
    relationship_id: str,
    origin: str,
    freshness: str,
    subject_id: str,
    object_id: str,
    evidence_source_id: str,
    evidence_locator: str,
    relation_type: str = "related_to",
    subject_type: str = "jira",
    object_type: str = "jira",
    evidence_source_type: str = "jira",
    evidence_revision: str = "r1",
) -> ScopedRelationship:
    return ScopedRelationship(
        relationship_id=relationship_id,
        origin=origin,
        freshness=freshness,
        relation_type=relation_type,
        subject_type=subject_type,
        subject_id=subject_id,
        object_type=object_type,
        object_id=object_id,
        evidence_source_type=evidence_source_type,
        evidence_source_id=evidence_source_id,
        evidence_revision=evidence_revision,
        evidence_locator=evidence_locator,
    )


def test_provider_removed_vs_deterministic_disagreement() -> None:
    removed = _edge(
        relationship_id="rel-provider",
        origin=ORIGIN_PROVIDER_DECLARED,
        freshness=FRESHNESS_REMOVED,
        subject_id="jira:PROJ-123",
        object_id="jira:PROJ-140",
        evidence_source_id="jira:PROJ-123",
        evidence_locator="jira-link",
    )
    deterministic = _edge(
        relationship_id="rel-det",
        origin=ORIGIN_DETERMINISTIC,
        freshness=FRESHNESS_CURRENT,
        subject_id="jira:PROJ-123",
        object_id="jira:PROJ-140",
        evidence_source_id="github:robot",
        evidence_source_type="github",
        evidence_locator="line=6",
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
    assert {side.locator for side in conflicts[0].sides} == {
        "provider_removed:jira-link",
        "deterministic:line=6",
    }


def test_provider_orphan_stale_vs_deterministic_is_disagreement() -> None:
    """provider_orphan maps to stale; still disagrees with current deterministic."""
    stale = _edge(
        relationship_id="rel-stale",
        origin=ORIGIN_PROVIDER_DECLARED,
        freshness=FRESHNESS_STALE,
        subject_id="jira:PROJ-140",
        object_id="jira:PROJ-123",
        evidence_source_id="jira:PROJ-123",
        evidence_locator="field=issuelinks",
    )
    det_a = _edge(
        relationship_id="rel-det-a",
        origin=ORIGIN_DETERMINISTIC,
        freshness=FRESHNESS_CURRENT,
        subject_type="github",
        subject_id="github:robot",
        object_id="jira:PROJ-123",
        evidence_source_type="github",
        evidence_source_id="github:robot",
        evidence_locator="line=6",
    )
    det_b = _edge(
        relationship_id="rel-det-b",
        origin=ORIGIN_DETERMINISTIC,
        freshness=FRESHNESS_CURRENT,
        subject_type="github",
        subject_id="github:robot",
        object_id="jira:PROJ-140",
        evidence_source_type="github",
        evidence_source_id="github:robot",
        evidence_locator="line=7",
    )
    scope = AuthorizedEvidenceScope(
        artifacts=(),
        relationships=(stale, det_a, det_b),
        context_outcomes={},
    )
    conflicts = detect_structural_conflicts(scope)
    assert len(conflicts) == 1
    assert conflicts[0].kind == KIND_RELATIONSHIP_DISAGREEMENT
    assert any(
        side.locator.startswith("provider_stale:") for side in conflicts[0].sides
    )


def test_fingerprint_keeps_distinct_unresolved_operations() -> None:
    contract = _artifact(
        "drive:api",
        contexts=("api_contract",),
        source_type="google_drive",
        parts=(
            ArtifactPart(
                kind="operation",
                part_key="post:/orders",
                operation_id="createOrder",
            ),
        ),
    )
    story = _artifact(
        "jira:PROJ-1",
        keys=("PROJ-1",),
        referenced_operation_ids=("refundOrder", "voidOrder"),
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
    unresolved = [c for c in conflicts if c.kind == KIND_UNRESOLVED_REFERENCE]
    assert len(unresolved) == 2
    locators = {
        side.locator
        for conflict in unresolved
        for side in conflict.sides
        if side.locator.startswith("reference:")
    }
    assert locators == {"reference:refundOrder", "reference:voidOrder"}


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
