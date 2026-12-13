"""Attach approved-memory resolutions to structural conflicts (#675 / #331)."""

from __future__ import annotations

from collections.abc import Sequence

from domain.project.conflicts import Conflict, ConflictResolution, dedupe_conflicts
from domain.project.ports import ApprovedMemoryItem, ConflictCitation


def label_conflict_resolutions(
    conflicts: Sequence[Conflict],
    decisions: Sequence[ApprovedMemoryItem],
) -> tuple[Conflict, ...]:
    """Attach matching current decisions that cite every conflicting side.

    Multiple matching decisions are all recorded (deterministic id order).
    Partial cites and non-current review states do not resolve.
    """
    current = [
        item
        for item in decisions
        if item.review_state == "current" and item.cites
    ]
    labelled: list[Conflict] = []
    for conflict in conflicts:
        side_keys = frozenset(side.identity_key() for side in conflict.sides)
        matching_ids: list[str] = []
        for decision in current:
            cite_keys = frozenset(_citation_key(cite) for cite in decision.cites)
            if side_keys <= cite_keys and side_keys:
                matching_ids.append(decision.item_id)
        if not matching_ids:
            labelled.append(conflict)
            continue
        matching_ids = sorted(set(matching_ids))
        labelled.append(
            Conflict(
                kind=conflict.kind,
                detection=conflict.detection,
                sides=conflict.sides,
                resolution=ConflictResolution(decision_ids=tuple(matching_ids)),
            )
        )
    return dedupe_conflicts(tuple(labelled))


def _citation_key(cite: ConflictCitation) -> tuple[str, str, str]:
    return (cite.source_type, cite.source_id, cite.revision)
