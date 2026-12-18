"""Plain run/score records for the Langfuse evaluation adapter.

These types must not import ``application`` (architecture layer rules).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class RunRecord:
    """One evaluation run to record in an experiment platform."""

    run_id: str
    name: str
    input_payload: Mapping[str, Any]
    output_payload: Mapping[str, Any]
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.run_id.strip():
            raise ValueError("run_id must be non-empty")
        if not self.name.strip():
            raise ValueError("name must be non-empty")
        object.__setattr__(self, "input_payload", dict(self.input_payload))
        object.__setattr__(self, "output_payload", dict(self.output_payload))
        object.__setattr__(self, "metadata", dict(self.metadata))


@dataclass(frozen=True, slots=True)
class ScoreRecord:
    """One numeric score attached to a run."""

    run_id: str
    name: str
    value: float
    comment: str | None = None

    def __post_init__(self) -> None:
        if not self.run_id.strip():
            raise ValueError("run_id must be non-empty")
        if not self.name.strip():
            raise ValueError("name must be non-empty")
        if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
            raise ValueError("value must be a number")
