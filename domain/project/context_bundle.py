"""Ephemeral project context bundle contracts (ADR 0011 §7, #673)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from domain.project.conflicts import Conflict
from domain.project.context_outcomes import ContextStatusEntry


BUILT_IN_PURPOSE_ANSWER = "answer"

SECTION_ANCHORS = "anchors"
SECTION_VERIFIED_RELATED = "verified_related"
SECTION_INFERRED_RELATED = "inferred_related"
SECTION_RETRIEVED_EVIDENCE = "retrieved_evidence"
SECTION_APPROVED_MEMORY = "approved_memory"
SECTION_COMPONENT_DEPENDENCIES = "component_dependencies"

DEFAULT_SECTION_WEIGHTS: Mapping[str, float] = {
    SECTION_ANCHORS: 0.25,
    SECTION_VERIFIED_RELATED: 0.25,
    SECTION_RETRIEVED_EVIDENCE: 0.30,
    SECTION_APPROVED_MEMORY: 0.15,
    SECTION_INFERRED_RELATED: 0.05,
}

DEPENDENCY_VERIFIED = "verified"
DEPENDENCY_INFERRED = "inferred"

EXCLUDED_STALE = "stale"
EXCLUDED_REMOVED = "removed"
EXCLUDED_NON_CURRENT = "non_current"
EXCLUDED_CROSS_PROJECT = "cross_project"
EXCLUDED_UNRESOLVED = "unresolved"

HISTORY_NOT_AVAILABLE = "not_available"
MEMORY_ABSENT = "absent"
MEMORY_EMPTY = "empty"


@dataclass(frozen=True, slots=True)
class ContextEvidenceMembership:
    """Per-context evidence roles for one bundle item (#674)."""

    context: str
    reason: str
    evidence_roles: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ContextBundleItem:
    """One evidence item in a context bundle section."""

    source_type: str
    source_id: str
    revision: str
    association: str
    text: str
    untrusted: bool = True
    relation_type: str | None = None
    relation_types: tuple[str, ...] = ()
    direction: str | None = None
    chunk_index: int | None = None
    review_state: str | None = None
    item_id: str | None = None
    label: str | None = None
    context_evidence: tuple[ContextEvidenceMembership, ...] = ()
    assertion: str | None = None
    relation_origin: str | None = None
    relation_verification: str | None = None


@dataclass(frozen=True, slots=True)
class ContextGroupEntry:
    """Reference from a context group to a budgeted item (#674)."""

    item_key: tuple[object, ...]
    evidence_roles: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ExcludedCounts:
    """Counts of evidence dropped with reasons."""

    reasons: Mapping[str, int] = field(default_factory=dict)

    def total(self) -> int:
        return sum(self.reasons.values())


@dataclass(frozen=True, slots=True)
class ContextBundleTrace:
    """Assembly steps, counts and budget use (#673)."""

    steps: tuple[str, ...]
    counts: Mapping[str, int]
    budget_limit: int
    budget_used: int
    truncated_sections: tuple[str, ...] = ()
    unresolved_anchors: tuple[str, ...] = ()
    memory_status: str = MEMORY_ABSENT
    history_status: str | None = None


@dataclass(frozen=True, slots=True)
class ComponentDependency:
    """Read-time cross-component edge group (ADR 0011 §11 / #676).

    Args:
        from_component_id (str): Subject-side component identifier.
        to_component_id (str): Object-side component identifier.
        from_name (str): Subject-side component name.
        to_name (str): Object-side component name.
        relationship_ids (tuple[str, ...]): Sorted cited relationship ids kept
            for the bundle. At most the first eight ids are returned.
        verification (str): ``verified`` or ``inferred``.
        relationship_count (int): Total distinct relationship ids for this pair
            before citation bounding. Equals ``len(relationship_ids)`` when
            nothing was omitted.
    """

    from_component_id: str
    to_component_id: str
    from_name: str
    to_name: str
    relationship_ids: tuple[str, ...]
    verification: str
    relationship_count: int = 0


@dataclass(frozen=True, slots=True)
class ProjectContextBundle:
    """Deterministic, project-scoped context bundle (#673 / #674 / #675 / #676).

    ``component_dependencies`` is a derived read of current cross-component
    relationships. It is never persisted and does not claim complete coverage.
    """

    project_id: str
    purpose: str
    anchors: tuple[ContextBundleItem, ...]
    verified_related: tuple[ContextBundleItem, ...]
    inferred_related: tuple[ContextBundleItem, ...]
    retrieved_evidence: tuple[ContextBundleItem, ...]
    approved_memory: tuple[ContextBundleItem, ...]
    excluded: ExcludedCounts
    trace: ContextBundleTrace
    context_groups: Mapping[str, tuple[ContextGroupEntry, ...]] = field(
        default_factory=dict
    )
    context_status: Mapping[str, ContextStatusEntry] = field(default_factory=dict)
    conflicts: tuple[Conflict, ...] = ()
    component_dependencies: tuple[ComponentDependency, ...] = ()


def item_identity_key(item: ContextBundleItem) -> tuple[object, ...]:
    """Stable identity used for dedupe, budgeting and context-group refs."""
    return (
        item.source_type,
        item.source_id,
        item.chunk_index,
        item.item_id,
    )
