"""needs_reconfirmation field and reconfirm semantics (#376)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from domain.artifact.models import ArtifactRef
from domain.knowledge import SourceReference
from domain.relationship.errors import RelationshipInputError
from domain.relationship.models import (
    ORIGIN_HUMAN_CONFIRMED,
    ORIGIN_PROVIDER_DECLARED,
    VERIFICATION_VERIFIED,
    EvidenceRef,
    Relationship,
)


def _edge(**overrides: object) -> Relationship:
    values: dict[str, object] = {
        "relationship_id": "rel_abc123",
        "project_id": "prj_orders",
        "subject": ArtifactRef(SourceReference("inst/PROJ:PROJ-140", "jira")),
        "relation_type": "tests",
        "object": ArtifactRef(SourceReference("inst/PROJ:PROJ-123", "jira")),
        "origin": ORIGIN_HUMAN_CONFIRMED,
        "verification": VERIFICATION_VERIFIED,
        "confidence": 1.0,
        "freshness": "stale",
        "evidence": (
            EvidenceRef(
                source=SourceReference("inst/PROJ:PROJ-140", "jira"),
                revision="r1",
                locator="link=A",
                extractor_id="jira_explicit_links",
            ),
        ),
        "first_seen_at": "2026-10-01T12:00:00Z",
        "last_verified_at": "2026-10-01T12:00:00Z",
        "decision_actor": "alice",
        "decision_at": "2026-10-01T12:00:00+00:00",
        "decision_version": 2,
        "needs_reconfirmation": True,
    }
    values.update(overrides)
    return Relationship(**values)  # type: ignore[arg-type]


def test_needs_reconfirmation_defaults_false() -> None:
    edge = _edge(needs_reconfirmation=False, freshness="current")
    assert edge.needs_reconfirmation is False


def test_reconfirm_clears_flag_preserves_first_seen_and_origin() -> None:
    edge = _edge()
    updated = edge.reconfirm(
        actor="bob", at=datetime(2026, 11, 1, tzinfo=timezone.utc)
    )

    assert updated.needs_reconfirmation is False
    assert updated.freshness == "current"
    assert updated.first_seen_at == edge.first_seen_at
    assert updated.origin == ORIGIN_HUMAN_CONFIRMED
    assert updated.decision_actor == "bob"
    assert updated.decision_version == edge.decision_version


def test_reconfirm_requires_flag() -> None:
    edge = _edge(needs_reconfirmation=False, freshness="current")
    with pytest.raises(RelationshipInputError, match="needs_reconfirmation"):
        edge.reconfirm(actor="bob", at=datetime(2026, 11, 1, tzinfo=timezone.utc))


def test_provider_origin_accepts_needs_reconfirmation_flag() -> None:
    edge = _edge(
        origin=ORIGIN_PROVIDER_DECLARED,
        needs_reconfirmation=True,
        freshness="stale",
    )
    assert edge.origin == ORIGIN_PROVIDER_DECLARED
    assert edge.needs_reconfirmation is True
