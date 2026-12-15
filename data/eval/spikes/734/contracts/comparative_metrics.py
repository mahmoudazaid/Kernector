"""Commercial differentiation metrics for #734 config comparison (A–G).

Technical precision/recall remain in scoring/report contracts. These metrics
compare operational cost and workflow fit. Never invent measured values.
"""

from __future__ import annotations

from typing import Any


COMPARATIVE_METRIC_KEYS = (
    "setup_time",
    "time_to_first_useful_result",
    "manual_intervention",
    "configuration_complexity",
    "cross_source_evidence_accuracy",
    "unique_valid_findings",
    "cost_per_analysis",
    "total_cost_of_ownership",
    "security_and_authorization",
    "repeatability",
    "workflow_integration",
)

ALLOWED_METRIC_STATUS = frozenset(
    {"not_measured", "measured", "unsupported", "blocked"}
)


class ComparativeMetricsError(ValueError):
    """Raised when comparative metric payloads are incomplete or fabricated."""


def _value_is_nonempty(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str) and not value.strip():
        return False
    if isinstance(value, (list, dict, tuple, set)) and len(value) == 0:
        return False
    return True


def validate_comparative_metrics(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Validate comparative metric rows; measured rows require a non-empty value."""
    if not isinstance(raw, dict):
        raise ComparativeMetricsError("comparative metrics must be an object")

    missing = [k for k in COMPARATIVE_METRIC_KEYS if k not in raw]
    if missing:
        raise ComparativeMetricsError(
            f"missing comparative metric keys: {missing}"
        )

    out: dict[str, dict[str, Any]] = {}
    for key in COMPARATIVE_METRIC_KEYS:
        row = raw[key]
        if not isinstance(row, dict):
            raise ComparativeMetricsError(f"{key} must be an object")
        status = str(row.get("status", "")).strip()
        if status not in ALLOWED_METRIC_STATUS:
            raise ComparativeMetricsError(
                f"{key}.status must be one of {sorted(ALLOWED_METRIC_STATUS)}"
            )
        notes = row.get("notes")
        if notes is not None and not isinstance(notes, str):
            raise ComparativeMetricsError(f"{key}.notes must be a string")
        has_value = "value" in row
        value = row.get("value") if has_value else None
        if status == "measured":
            if not has_value or not _value_is_nonempty(value):
                raise ComparativeMetricsError(
                    f"{key}: measured status requires a non-empty value "
                    "(do not invent results)"
                )
        elif has_value and _value_is_nonempty(value):
            raise ComparativeMetricsError(
                f"{key}: status {status!r} must not include a value"
            )
        out[key] = dict(row)
    return out
