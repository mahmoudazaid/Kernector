"""Software Delivery context selection policies (#674 / ADR 0011 §10.3)."""

from __future__ import annotations

from domain.project.selection_policy import (
    AssertionRule,
    ContextRoleBudget,
    ContextSelectionPolicy,
    TwoHopPath,
    TwoHopPathStep,
)
from domain.relationship.models import VERIFICATION_VERIFIED

_SD_ASSERTION_RULES: tuple[AssertionRule, ...] = (
    AssertionRule(
        relation_type="implements",
        label="implementation_evidence",
        origins=frozenset({"provider_declared", "human_confirmed", "inferred"}),
        verifications=frozenset({VERIFICATION_VERIFIED}),
    ),
    AssertionRule(relation_type="references", label="mention"),
)

_QUERY_SEED_LIMIT = 8

SOFTWARE_DELIVERY_TEST_DESIGN = ContextSelectionPolicy(
    purpose="test_design",
    contexts={
        "business": ContextRoleBudget(("behaviour",)),
        "api_contract": ContextRoleBudget(("behaviour",)),
        "frontend": ContextRoleBudget(("behaviour", "implementation")),
        "backend": ContextRoleBudget(("behaviour", "implementation")),
        "operations": ContextRoleBudget(()),
        "testing": ContextRoleBudget(("coverage", "conventions")),
        "documentation": ContextRoleBudget(("behaviour", "conventions")),
    },
    claim_roles=("behaviour",),
    assertion_rules=_SD_ASSERTION_RULES,
    query_seed_limit=_QUERY_SEED_LIMIT,
)

SOFTWARE_DELIVERY_IMPLEMENTATION_CONTEXT = ContextSelectionPolicy(
    purpose="implementation_context",
    contexts={
        "business": ContextRoleBudget(("behaviour",)),
        "api_contract": ContextRoleBudget(("behaviour",)),
        "frontend": ContextRoleBudget(("implementation", "conventions")),
        "backend": ContextRoleBudget(("implementation", "conventions")),
        "operations": ContextRoleBudget(("implementation", "conventions")),
        "testing": ContextRoleBudget(("coverage", "conventions")),
        "documentation": ContextRoleBudget(("behaviour",)),
    },
    claim_roles=(),
    assertion_rules=_SD_ASSERTION_RULES,
    two_hop_paths=(
        TwoHopPath(
            steps=(
                TwoHopPathStep(
                    relation_type="references",
                    direction="outward",
                    endpoint_contexts=frozenset({"api_contract"}),
                ),
                TwoHopPathStep(
                    relation_type="references",
                    direction="inward",
                    endpoint_contexts=frozenset({"frontend", "backend"}),
                ),
            ),
            anchor_contexts=frozenset({"business"}),
        ),
    ),
    derived_sections=("technology_profile",),
    query_seed_limit=_QUERY_SEED_LIMIT,
)

SOFTWARE_DELIVERY_REQUIREMENT_STATUS = ContextSelectionPolicy(
    purpose="requirement_status",
    contexts={
        "business": ContextRoleBudget(("behaviour",)),
        "api_contract": ContextRoleBudget(("behaviour",)),
        "frontend": ContextRoleBudget(("implementation",)),
        "backend": ContextRoleBudget(("implementation",)),
        "operations": ContextRoleBudget(("implementation",)),
        "testing": ContextRoleBudget(("coverage",)),
        "documentation": ContextRoleBudget(("behaviour",)),
    },
    claim_roles=("behaviour",),
    assertion_rules=_SD_ASSERTION_RULES,
    query_seed_limit=_QUERY_SEED_LIMIT,
)

SOFTWARE_DELIVERY_SELECTION_POLICIES: tuple[ContextSelectionPolicy, ...] = (
    SOFTWARE_DELIVERY_TEST_DESIGN,
    SOFTWARE_DELIVERY_IMPLEMENTATION_CONTEXT,
    SOFTWARE_DELIVERY_REQUIREMENT_STATUS,
)
