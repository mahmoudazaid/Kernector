"""Shared conflict contract for structural and model detection (#675 / #389)."""

from __future__ import annotations

from dataclasses import dataclass

from domain.project.errors import ProjectInputError
from domain.project.models import require_token

DETECTION_STRUCTURAL = "structural"
DETECTION_MODEL = "model"
_ALLOWED_DETECTION = frozenset({DETECTION_STRUCTURAL, DETECTION_MODEL})

KIND_DUPLICATE_KEY = "duplicate_key"
KIND_UNRESOLVED_REFERENCE = "unresolved_reference"
KIND_RELATIONSHIP_DISAGREEMENT = "relationship_disagreement"
KIND_PENDING_CHALLENGE = "pending_challenge"


@dataclass(frozen=True, slots=True)
class ConflictSide:
    """One cited side of a conflict (ADR 0011 §10.4)."""

    source_type: str
    source_id: str
    revision: str
    locator: str

    def __post_init__(self) -> None:
        require_token(self.source_type, "source_type")
        if not isinstance(self.source_id, str) or not self.source_id.strip():
            raise ProjectInputError("source_id must be a non-empty string")
        if not isinstance(self.revision, str) or not self.revision.strip():
            raise ProjectInputError("revision must be a non-empty string")
        if not isinstance(self.locator, str) or not self.locator.strip():
            raise ProjectInputError("locator must be a non-empty string")

    def identity_key(self) -> tuple[str, str, str]:
        """Canonical side identity for matching and dedupe."""
        return (self.source_type, self.source_id, self.revision)


@dataclass(frozen=True, slots=True)
class ConflictResolution:
    """Approved decision(s) that cite every conflicting side (#331 / #675)."""

    decision_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.decision_ids:
            raise ProjectInputError("decision_ids must not be empty")
        ids = tuple(require_token(item_id, "decision_id") for item_id in self.decision_ids)
        if len(set(ids)) != len(ids):
            raise ProjectInputError("decision_ids must be unique")
        object.__setattr__(self, "decision_ids", ids)


@dataclass(frozen=True, slots=True)
class Conflict:
    """Conflict that cites every side; never silently ranked (ADR 0011 §10.4)."""

    kind: str
    detection: str
    sides: tuple[ConflictSide, ...]
    resolution: ConflictResolution | None = None

    def __post_init__(self) -> None:
        require_token(self.kind, "kind")
        if self.detection not in _ALLOWED_DETECTION:
            raise ProjectInputError(
                "detection must be 'structural' or 'model'"
            )
        if not isinstance(self.sides, tuple) or len(self.sides) < 2:
            raise ProjectInputError("sides must contain at least two ConflictSide")
        if not all(isinstance(side, ConflictSide) for side in self.sides):
            raise ProjectInputError("sides must be a tuple of ConflictSide")
        if self.resolution is not None and not isinstance(
            self.resolution, ConflictResolution
        ):
            raise ProjectInputError("resolution must be ConflictResolution or None")

    def fingerprint(self) -> tuple[object, ...]:
        """Deterministic identity for dedupe within one report.

        Locators are included so distinct claims between the same documents
        (for example two missing operations) do not collapse.
        """
        side_keys = frozenset(
            (*side.identity_key(), side.locator) for side in self.sides
        )
        return (self.kind, self.detection, side_keys)


def sort_conflicts(conflicts: tuple[Conflict, ...]) -> tuple[Conflict, ...]:
    """Stable, reproducible conflict ordering."""
    return tuple(
        sorted(
            conflicts,
            key=lambda conflict: (
                conflict.kind,
                conflict.detection,
                tuple(
                    sorted(
                        (*side.identity_key(), side.locator)
                        for side in conflict.sides
                    )
                ),
            ),
        )
    )


def dedupe_conflicts(conflicts: tuple[Conflict, ...]) -> tuple[Conflict, ...]:
    """Keep first occurrence of each fingerprint, then sort."""
    seen: set[tuple[object, ...]] = set()
    unique: list[Conflict] = []
    for conflict in conflicts:
        key = conflict.fingerprint()
        if key in seen:
            continue
        seen.add(key)
        unique.append(conflict)
    return sort_conflicts(tuple(unique))
