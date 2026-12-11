"""Composition-registered kind/stage vocabulary (ADR 0019 §12).

Core holds only the name pattern. Connectors, chat wiring, and future packs
register their words here at composition time instead of editing domain code.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable

from domain.progress import is_valid_name


class ProgressVocabularyRegistry:
    """Thread-safe ``ProgressVocabulary`` populated during composition."""

    def __init__(self) -> None:
        self._stages: dict[str, frozenset[str]] = {}
        self._lock = threading.Lock()

    def register(self, kind: str, stages: Iterable[str]) -> None:
        """Register *kind* and add *stages* to it (idempotent, additive).

        Args:
            kind: Operation kind matching ``^[a-z][a-z0-9_]{0,47}$``.
            stages: Stage words for the kind, same pattern.

        Raises:
            ValueError: *kind* or a stage does not match the pattern.
        """
        words = tuple(stages)
        if not is_valid_name(kind):
            raise ValueError("progress kind must match ^[a-z][a-z0-9_]{0,47}$")
        for stage in words:
            if not is_valid_name(stage):
                raise ValueError("progress stage must match ^[a-z][a-z0-9_]{0,47}$")
        with self._lock:
            self._stages[kind] = self._stages.get(kind, frozenset()) | frozenset(words)

    def has_kind(self, kind: str) -> bool:
        """Return whether *kind* is registered."""
        return kind in self._stages

    def allows(self, kind: str, stage: str) -> bool:
        """Return whether *stage* is registered for *kind*."""
        return stage in self._stages.get(kind, frozenset())

    def stages_for(self, kind: str) -> frozenset[str]:
        """Return the stages registered for *kind* (empty when unknown)."""
        return self._stages.get(kind, frozenset())
