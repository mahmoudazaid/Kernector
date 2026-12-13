"""Gold conflicts.yaml drives structural detector expectations (#675)."""

from __future__ import annotations

from pathlib import Path

import yaml

from application.project.authorized_evidence import (
    AuthorizedEvidenceScope,
    ScopedArtifact,
    ScopedRelationship,
)
from application.project.detect_structural_conflicts import detect_structural_conflicts
from domain.artifact.models import ArtifactPart
from domain.project.context_outcomes import ContextOutcome
from test.fixtures.project_intelligence.loader import fixture_path, read_text

_GOLD = fixture_path("gold", "conflicts.yaml")
_BROKEN = fixture_path("api", "broken.yaml")

_OUTCOME = {
    "available": ContextOutcome.AVAILABLE,
    "empty": ContextOutcome.EMPTY,
    "not_associated": ContextOutcome.NOT_ASSOCIATED,
    "unsupported": ContextOutcome.UNSUPPORTED,
    "stale_only": ContextOutcome.STALE_ONLY,
    "excluded_by_purpose": ContextOutcome.EXCLUDED_BY_PURPOSE,
}


def _scope_from_evidence(evidence: dict) -> AuthorizedEvidenceScope:
    artifacts = tuple(
        ScopedArtifact(
            source_type=item["source_type"],
            source_id=item["source_id"],
            revision=item.get("revision", "r1"),
            external_keys=tuple(item.get("external_keys", ())),
            parts=tuple(
                ArtifactPart(
                    kind=part["kind"],
                    part_key=part["part_key"],
                    operation_id=part.get("operation_id"),
                )
                for part in item.get("parts", ())
            ),
            contexts=tuple(item.get("contexts", ())),
            diagnostic=item.get("diagnostic"),
            referenced_operation_ids=tuple(
                item.get("referenced_operation_ids", ())
            ),
        )
        for item in evidence.get("artifacts", ())
    )
    relationships = tuple(
        ScopedRelationship(
            relationship_id=edge["relationship_id"],
            origin=edge["origin"],
            freshness=edge["freshness"],
            relation_type=edge["relation_type"],
            subject_type=edge["subject_type"],
            subject_id=edge["subject_id"],
            subject_revision=edge["subject_revision"],
            object_type=edge["object_type"],
            object_id=edge["object_id"],
            object_revision=edge["object_revision"],
            locator=edge["locator"],
        )
        for edge in evidence.get("relationships", ())
    )
    outcomes = {
        key: _OUTCOME[value]
        for key, value in evidence.get("context_outcomes", {}).items()
    }
    return AuthorizedEvidenceScope(
        artifacts=artifacts,
        relationships=relationships,
        context_outcomes=outcomes,
    )


def test_gold_conflicts_one_of_each_structural_kind() -> None:
    payload = yaml.safe_load(_GOLD.read_text(encoding="utf-8"))
    entries = payload["conflicts"]
    kinds = [entry["kind"] for entry in entries]
    assert kinds == [
        "duplicate_key",
        "unresolved_reference",
        "relationship_disagreement",
    ]
    for entry in entries:
        assert entry["detection"] == "structural"
        scope = _scope_from_evidence(entry["evidence"])
        conflicts = detect_structural_conflicts(scope)
        assert len(conflicts) == 1, entry["kind"]
        assert conflicts[0].kind == entry["kind"]
        assert conflicts[0].detection == "structural"
        assert len(conflicts[0].sides) >= 2


def test_broken_api_fixture_exists_and_is_malformed() -> None:
    text = read_text("api/broken.yaml")
    payload = yaml.safe_load(text)
    assert payload.get("broken") is True
    assert not isinstance(payload.get("paths"), dict)
    assert Path(_BROKEN).is_file()
