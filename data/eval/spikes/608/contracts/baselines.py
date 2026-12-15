"""#608 baseline ids and #734 Config B/C handoff mapping."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


BASELINE_IDS = frozenset({"M375", "G", "G+M375", "SG"})

# Keep #734 Config B/C naming unchanged; map explicitly.
HANDOFF_MAP = {
    "G": "C",  # Graphify-primary readiness
    "G+M375": "B",  # Graphify-assisted readiness
}


@dataclass(frozen=True)
class BaselineSpec:
    """One measured baseline for the spike."""

    baseline_id: str
    description: str
    maps_to_734_config: str | None
    required: bool


BASELINE_SPECS = (
    BaselineSpec("M375", "#375 matchers-only", None, True),
    BaselineSpec("G", "Graphify-only (OSS CLI)", "C", True),
    BaselineSpec("G+M375", "Graphify + #375 matchers", "B", True),
    BaselineSpec("SG", "Sourcegraph-only", None, False),
)


class BaselineError(ValueError):
    """Raised for unknown or incomplete baseline sets."""


def validate_baseline_id(baseline_id: str) -> str:
    if baseline_id not in BASELINE_IDS:
        raise BaselineError(f"unknown baseline_id: {baseline_id!r}")
    return baseline_id


def handoff_config_for(baseline_id: str) -> str | None:
    validate_baseline_id(baseline_id)
    return HANDOFF_MAP.get(baseline_id)


def readiness_payload(
    *,
    config_b: str,
    config_c: str,
    blockers: list[str],
    graphify_pins: dict[str, Any],
) -> dict[str, Any]:
    """Build #734 readiness.json without declaring product GO/NO-GO."""
    allowed = {"ready", "blocked", "partial"}
    if config_b not in allowed or config_c not in allowed:
        raise BaselineError("config readiness must be ready|blocked|partial")
    return {
        "config_b": config_b,
        "config_c": config_c,
        "baseline_map": dict(HANDOFF_MAP),
        "blockers": list(blockers),
        "graphify_pins": dict(graphify_pins),
        "declares_734_product_decision": False,
    }
