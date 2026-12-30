"""Immutable EvalRunContext shared by all Config A seam calls."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EvalRunContext:
    """Pinned per-case evaluation context."""

    workspace_id: str
    project_id: str
    caller: Any
    evidence_cutoff_at: str
    case_id: str
    source_id: str
    query: str
    pins: dict[str, Any]
    index_root: str
    shopnova_eval_authorized: bool = False
