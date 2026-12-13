"""ConflictScopeBuilder relationship filters (#675 review)."""

from __future__ import annotations

from application.project.conflict_scope_builder import ConflictScopeBuilder
from application.relationship.list import (
    RelationshipEndpointView,
    RelationshipEvidenceView,
    RelationshipView,
)
from domain.relationship.models import (
    FRESHNESS_CURRENT,
    FRESHNESS_STALE,
    ORIGIN_DETERMINISTIC,
    ORIGIN_PROVIDER_DECLARED,
    VERIFICATION_REJECTED,
    VERIFICATION_VERIFIED,
)


def _endpoint(
    *,
    source_type: str | None = "jira",
    source_id: str | None = "jira:PROJ-1",
    kind: str = "artifact",
    key: str | None = None,
) -> RelationshipEndpointView:
    return RelationshipEndpointView(
        kind=kind,
        key=key,
        source_type=source_type,
        source_id=source_id,
        part_key=None,
        contexts=(),
    )


def _evidence() -> RelationshipEvidenceView:
    return RelationshipEvidenceView(
        source_type="jira",
        source_id="jira:PROJ-1",
        revision="r1",
        locator="line=1",
        extractor_id="api_operation.mention",
    )


def _view(
    *,
    origin: str,
    freshness: str,
    verification: str = VERIFICATION_VERIFIED,
    evidence: tuple[RelationshipEvidenceView, ...] = (),
    object_kind: str = "artifact",
    object_key: str | None = None,
) -> RelationshipView:
    return RelationshipView(
        relationship_id="rel-1",
        project_id="prj",
        relation_type="references",
        direction="forward",
        subject=_endpoint(),
        object=_endpoint(
            kind=object_kind,
            key=object_key,
            source_type="unresolved" if object_kind == "unresolved" else "jira",
            source_id="unresolved:op" if object_kind == "unresolved" else "jira:B",
        ),
        origin=origin,
        verification=verification,
        freshness=freshness,
        confidence=1.0,
        evidence=evidence,
        decision_actor=None,
        decision_at=None,
    )


def test_rejected_edge_never_enters_scope() -> None:
    builder = ConflictScopeBuilder()
    builder.add_relationship_view(
        _view(
            origin=ORIGIN_PROVIDER_DECLARED,
            freshness=FRESHNESS_STALE,
            verification=VERIFICATION_REJECTED,
        )
    )
    scope = builder.build(context_status={}, policy=None)
    assert scope.relationships == ()


def test_stale_provider_with_live_evidence_skips_disagreement() -> None:
    builder = ConflictScopeBuilder()
    builder.add_relationship_view(
        _view(
            origin=ORIGIN_PROVIDER_DECLARED,
            freshness=FRESHNESS_STALE,
            evidence=(_evidence(),),
        )
    )
    builder.add_relationship_view(
        _view(
            origin=ORIGIN_DETERMINISTIC,
            freshness=FRESHNESS_CURRENT,
            evidence=(_evidence(),),
        )
    )
    scope = builder.build(context_status={}, policy=None)
    assert len(scope.relationships) == 1
    assert scope.relationships[0].origin == ORIGIN_DETERMINISTIC


def test_unresolved_stamp_skips_non_current() -> None:
    builder = ConflictScopeBuilder()
    builder.add_relationship_view(
        _view(
            origin=ORIGIN_DETERMINISTIC,
            freshness=FRESHNESS_STALE,
            evidence=(_evidence(),),
            object_kind="unresolved",
            object_key="POST /missing",
        )
    )
    scope = builder.build(context_status={}, policy=None)
    assert scope.artifacts == ()
