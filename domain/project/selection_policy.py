"""Context selection policy contracts (#674 / ADR 0011 §10.3).

Purpose names, context tokens, evidence roles and assertion labels are opaque.
Packs supply meaning as data. The core owns only the built-in ``answer`` purpose.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from domain.project.context_bundle import BUILT_IN_PURPOSE_ANSWER
from domain.project.errors import ProjectInputError
from domain.relationship.errors import RelationshipInputError
from domain.relationship.models import _require_relation_type

_TOKEN = re.compile(r"[a-z][a-z0-9_]*")
_MAX_TOKEN_LENGTH = 64


def _require_token(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise ProjectInputError(
            f"{field_name} must be a string, got {type(value).__name__}"
        )
    if len(value) > _MAX_TOKEN_LENGTH or not _TOKEN.fullmatch(value):
        raise ProjectInputError(
            f"{field_name} must fullmatch [a-z][a-z0-9_]* and be at most "
            f"{_MAX_TOKEN_LENGTH} characters"
        )
    return value


def _require_policy_relation_type(value: object, field_name: str) -> str:
    """Validate *value* with the relationship model's relation_type grammar."""
    try:
        return _require_relation_type(value)
    except RelationshipInputError as exc:
        raise ProjectInputError(f"{field_name}: {exc}") from exc


@dataclass(frozen=True, slots=True)
class AssertionRule:
    """Pack-declared mapping from a relation edge to an assertion label."""

    relation_type: str
    label: str
    origins: frozenset[str] | None = None
    verifications: frozenset[str] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "relation_type",
            _require_policy_relation_type(self.relation_type, "relation_type"),
        )
        object.__setattr__(self, "label", _require_token(self.label, "label"))
        if self.origins is not None:
            origins = frozenset(
                _require_token(item, "origins") for item in self.origins
            )
            object.__setattr__(self, "origins", origins)
        if self.verifications is not None:
            verifications = frozenset(
                _require_token(item, "verifications") for item in self.verifications
            )
            object.__setattr__(self, "verifications", verifications)


@dataclass(frozen=True, slots=True)
class TwoHopPathStep:
    """One hop in a declared two-hop path (opaque relation + optional contexts)."""

    relation_type: str
    direction: str
    endpoint_contexts: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "relation_type",
            _require_policy_relation_type(self.relation_type, "relation_type"),
        )
        if self.direction not in {"outward", "inward"}:
            raise ProjectInputError(
                "two-hop step direction must be 'outward' or 'inward'"
            )
        contexts = frozenset(
            _require_token(item, "endpoint_contexts")
            for item in self.endpoint_contexts
        )
        object.__setattr__(self, "endpoint_contexts", contexts)


@dataclass(frozen=True, slots=True)
class TwoHopPath:
    """Exactly two hops, followed only from matching anchors (#674)."""

    steps: tuple[TwoHopPathStep, TwoHopPathStep]
    anchor_contexts: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if len(self.steps) != 2:
            raise ProjectInputError("two-hop path must declare exactly two steps")
        contexts = frozenset(
            _require_token(item, "anchor_contexts") for item in self.anchor_contexts
        )
        object.__setattr__(self, "anchor_contexts", contexts)


@dataclass(frozen=True, slots=True)
class ContextRoleBudget:
    """Evidence roles and budget weight for one context under a purpose."""

    evidence_roles: tuple[str, ...]
    weight: float = 1.0

    def __post_init__(self) -> None:
        roles = tuple(
            _require_token(role, "evidence_roles") for role in self.evidence_roles
        )
        object.__setattr__(self, "evidence_roles", roles)
        if not isinstance(self.weight, (int, float)) or isinstance(self.weight, bool):
            raise ProjectInputError("context weight must be a finite number")
        if not math.isfinite(float(self.weight)) or float(self.weight) < 0:
            raise ProjectInputError("context weight must be a non-negative finite number")
        object.__setattr__(self, "weight", float(self.weight))


@dataclass(frozen=True, slots=True)
class ContextSelectionPolicy:
    """Pack-registered selection policy for one purpose (#674)."""

    purpose: str
    contexts: Mapping[str, ContextRoleBudget]
    claim_roles: tuple[str, ...] = ()
    assertion_rules: tuple[AssertionRule, ...] = ()
    two_hop_paths: tuple[TwoHopPath, ...] = ()
    derived_sections: tuple[str, ...] = ()
    query_seed_limit: int | None = None

    def __post_init__(self) -> None:
        purpose = _require_token(self.purpose, "purpose")
        if purpose == BUILT_IN_PURPOSE_ANSWER:
            raise ProjectInputError(
                "packs cannot register or redefine the built-in 'answer' purpose"
            )
        object.__setattr__(self, "purpose", purpose)
        contexts: dict[str, ContextRoleBudget] = {}
        for key, budget in self.contexts.items():
            token = _require_token(key, "contexts")
            if not isinstance(budget, ContextRoleBudget):
                raise ProjectInputError("contexts values must be ContextRoleBudget")
            # Empty evidence_roles = structurally excluded (ADR 0011 §10.3).
            contexts[token] = budget
        object.__setattr__(self, "contexts", dict(contexts))
        object.__setattr__(
            self,
            "claim_roles",
            tuple(_require_token(role, "claim_roles") for role in self.claim_roles),
        )
        object.__setattr__(
            self,
            "derived_sections",
            tuple(
                _require_token(section, "derived_sections")
                for section in self.derived_sections
            ),
        )
        if self.query_seed_limit is not None:
            if (
                not isinstance(self.query_seed_limit, int)
                or isinstance(self.query_seed_limit, bool)
                or self.query_seed_limit < 1
            ):
                raise ProjectInputError(
                    "query_seed_limit must be a positive integer when set"
                )

    def included_contexts(self) -> tuple[str, ...]:
        """Return contexts that declare at least one evidence role."""
        return tuple(
            context
            for context, budget in self.contexts.items()
            if budget.evidence_roles
        )

    def roles_for(self, context: str) -> tuple[str, ...] | None:
        """Return roles for *context*, ``()`` when excluded, or ``None`` if unknown."""
        budget = self.contexts.get(context)
        if budget is None:
            return None
        return budget.evidence_roles


@dataclass(frozen=True, slots=True)
class ContextSelectionPolicyRegistry:
    """Immutable purpose → policy map built at composition time."""

    policies: Mapping[str, ContextSelectionPolicy]

    def __post_init__(self) -> None:
        frozen: dict[str, ContextSelectionPolicy] = {}
        for purpose, policy in self.policies.items():
            token = _require_token(purpose, "purpose")
            if token == BUILT_IN_PURPOSE_ANSWER:
                raise ProjectInputError(
                    "registry cannot contain the built-in 'answer' purpose"
                )
            if not isinstance(policy, ContextSelectionPolicy):
                raise ProjectInputError("registry values must be ContextSelectionPolicy")
            if policy.purpose != token:
                raise ProjectInputError(
                    "registry key must match ContextSelectionPolicy.purpose"
                )
            if token in frozen:
                raise ProjectInputError(f"duplicate purpose registration: {token}")
            frozen[token] = policy
        object.__setattr__(self, "policies", dict(frozen))

    def get(self, purpose: str) -> ContextSelectionPolicy | None:
        """Return the policy for *purpose*, or ``None`` when unregistered."""
        return self.policies.get(purpose)

    def has(self, purpose: str) -> bool:
        return purpose in self.policies

    @classmethod
    def from_policies(
        cls, policies: Sequence[ContextSelectionPolicy]
    ) -> ContextSelectionPolicyRegistry:
        """Build a registry, rejecting duplicate purposes."""
        mapping: dict[str, ContextSelectionPolicy] = {}
        for policy in policies:
            if policy.purpose in mapping:
                raise ProjectInputError(
                    f"duplicate purpose registration: {policy.purpose}"
                )
            mapping[policy.purpose] = policy
        return cls(policies=mapping)
