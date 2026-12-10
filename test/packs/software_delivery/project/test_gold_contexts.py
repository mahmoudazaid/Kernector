"""Gold contexts.yaml matches classify_contexts for fixture facts (#371 / #674)."""

from __future__ import annotations

from pathlib import Path

import yaml

from application.artifact.classify import classify_contexts
from domain.artifact.facts import ArtifactStructuralFacts
from packs.software_delivery.project.classification_rules import (
    SOFTWARE_DELIVERY_CONTEXT_RULES,
)

_GOLD = (
    Path(__file__).resolve().parents[3]
    / "fixtures"
    / "project_intelligence"
    / "v1"
    / "gold"
    / "contexts.yaml"
)

# Structural facts aligned with ADR 0011 end-to-end association roles.
_FACTS: dict[tuple[str, str], ArtifactStructuralFacts] = {
    ("jira", "PROJ-123"): ArtifactStructuralFacts(
        provider_type_field="Story",
        association_roles=("business",),
    ),
    ("jira", "PROJ-130"): ArtifactStructuralFacts(
        provider_type_field="Story",
        association_roles=("business",),
    ),
    ("jira", "PROJ-140"): ArtifactStructuralFacts(
        provider_type_field="Test",
        association_roles=("business",),
    ),
    ("repo", "acme/proj-orders/orders/cancel.py"): ArtifactStructuralFacts(
        path="orders/cancel.py",
        filename="cancel.py",
        association_roles=("backend", "api_contract"),
    ),
    ("repo", "acme/proj-orders/api/openapi.yaml"): ArtifactStructuralFacts(
        path="api/openapi.yaml",
        filename="openapi.yaml",
        valid_spec_root=True,
        association_roles=("backend",),
        path_prefix_roles=(("api/", "backend"),),
    ),
    ("repo", "acme/proj-orders/docs/orders.md"): ArtifactStructuralFacts(
        path="docs/orders.md",
        filename="orders.md",
        association_roles=("backend",),
    ),
    ("repo", "acme/proj-tests/tests/orders/cancel_order.robot"): ArtifactStructuralFacts(
        path="tests/orders/cancel_order.robot",
        filename="cancel_order.robot",
        association_roles=("testing",),
    ),
    ("repo", "acme/proj-web/lib/api/orders.ts"): ArtifactStructuralFacts(
        path="lib/api/orders.ts",
        filename="orders.ts",
        association_roles=("frontend",),
        path_prefix_roles=(("lib/", "frontend"),),
    ),
    (
        "repo",
        "acme/proj-web/components/CancelOrderButton.tsx",
    ): ArtifactStructuralFacts(
        path="components/CancelOrderButton.tsx",
        filename="CancelOrderButton.tsx",
        association_roles=("frontend",),
        path_prefix_roles=(("components/", "frontend"),),
    ),
}


def test_gold_contexts_match_classify_contexts() -> None:
    payload = yaml.safe_load(_GOLD.read_text(encoding="utf-8"))
    artifacts = payload["artifacts"]
    assert len(artifacts) == len(_FACTS)
    for entry in artifacts:
        key = (entry["source_type"], entry["source_id"])
        facts = _FACTS[key]
        actual = {
            (item.context, item.reason)
            for item in classify_contexts(facts, SOFTWARE_DELIVERY_CONTEXT_RULES)
        }
        expected = {
            (item["context"], item["reason"]) for item in entry["contexts"]
        }
        assert actual == expected, key
