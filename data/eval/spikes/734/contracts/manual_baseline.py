"""PROTOCOL §11 manual baseline measurement schema."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


REQUIRED_FIELDS = (
    "record_id",
    "case_id",
    "reviewer_id",
    "condition",
    "order_index",
    "reviewer_experience_band",
    "timings_minutes",
    "quality",
)

ALLOWED_CONDITIONS = frozenset(
    {"manual", "kernector_assisted", "config_g_assisted"}
)
ALLOWED_EXPERIENCE = frozenset({"novice", "intermediate", "expert", "unknown"})

REQUIRED_TIMING_KEYS = frozenset(
    {
        "impact_analysis",
        "verification_correction",
        "missed_impact_investigation",
        "false_positive_investigation",
    }
)

REQUIRED_QUALITY_KEYS = frozenset(
    {
        "missed_impacts_count",
        "false_positives_investigated_count",
    }
)


class ManualBaselineContractError(ValueError):
    """Raised when a manual baseline record is invalid."""


@dataclass(frozen=True)
class ManualBaselineRecord:
    """One PROTOCOL §11 observation for a case × reviewer × condition."""

    record_id: str
    case_id: str
    reviewer_id: str
    condition: str
    order_index: int
    reviewer_experience_band: str
    timings_minutes: dict[str, float]
    quality: dict[str, int]
    cost_per_analysis: float | None
    notes: str | None
    raw: dict[str, Any]

    def total_effort_minutes(self) -> float:
        return float(sum(self.timings_minutes.values()))


def validate_manual_baseline_record(raw: dict[str, Any]) -> ManualBaselineRecord:
    """Validate a PROTOCOL §11 capture row."""
    if not isinstance(raw, dict):
        raise ManualBaselineContractError("manual baseline must be an object")
    missing = [f for f in REQUIRED_FIELDS if f not in raw]
    if missing:
        raise ManualBaselineContractError(f"missing required fields: {missing}")

    condition = str(raw["condition"])
    if condition not in ALLOWED_CONDITIONS:
        raise ManualBaselineContractError(
            f"condition must be one of {sorted(ALLOWED_CONDITIONS)}"
        )

    experience = str(raw["reviewer_experience_band"])
    if experience not in ALLOWED_EXPERIENCE:
        raise ManualBaselineContractError(
            f"reviewer_experience_band must be one of {sorted(ALLOWED_EXPERIENCE)}"
        )

    timings = raw["timings_minutes"]
    if not isinstance(timings, dict):
        raise ManualBaselineContractError("timings_minutes must be an object")
    timing_missing = REQUIRED_TIMING_KEYS - set(timings)
    if timing_missing:
        raise ManualBaselineContractError(
            f"timings_minutes missing keys: {sorted(timing_missing)}"
        )
    normalized_timings: dict[str, float] = {}
    for key in sorted(REQUIRED_TIMING_KEYS):
        value = float(timings[key])
        if value < 0:
            raise ManualBaselineContractError(f"timing {key} must be >= 0")
        normalized_timings[key] = value

    quality = raw["quality"]
    if not isinstance(quality, dict):
        raise ManualBaselineContractError("quality must be an object")
    quality_missing = REQUIRED_QUALITY_KEYS - set(quality)
    if quality_missing:
        raise ManualBaselineContractError(
            f"quality missing keys: {sorted(quality_missing)}"
        )
    normalized_quality = {
        key: int(quality[key]) for key in sorted(REQUIRED_QUALITY_KEYS)
    }
    for key, value in normalized_quality.items():
        if value < 0:
            raise ManualBaselineContractError(f"quality {key} must be >= 0")

    order_index = int(raw["order_index"])
    if order_index < 0:
        raise ManualBaselineContractError("order_index must be >= 0")

    cost = raw.get("cost_per_analysis")
    if cost is not None:
        cost = float(cost)
        if cost < 0:
            raise ManualBaselineContractError("cost_per_analysis must be >= 0")

    notes = raw.get("notes")
    if notes is not None:
        notes = str(notes)

    return ManualBaselineRecord(
        record_id=str(raw["record_id"]),
        case_id=str(raw["case_id"]),
        reviewer_id=str(raw["reviewer_id"]),
        condition=condition,
        order_index=order_index,
        reviewer_experience_band=experience,
        timings_minutes=normalized_timings,
        quality=normalized_quality,
        cost_per_analysis=cost,
        notes=notes,
        raw=raw,
    )


_ASSISTED_CONDITIONS = frozenset(
    condition for condition in ALLOWED_CONDITIONS if condition != "manual"
)


def summarize_pair(
    manual: ManualBaselineRecord,
    assisted: ManualBaselineRecord,
) -> dict[str, Any]:
    """
    Net savings for a comparable manual vs assisted pair.

    Accepts any assisted condition (``kernector_assisted``,
    ``config_g_assisted``, …). Requires same case_id.
    """
    if manual.case_id != assisted.case_id:
        raise ManualBaselineContractError("pair requires same case_id")
    if manual.condition != "manual" or assisted.condition not in _ASSISTED_CONDITIONS:
        raise ManualBaselineContractError(
            "pair requires manual + assisted conditions "
            f"(assisted one of {sorted(_ASSISTED_CONDITIONS)})"
        )
    manual_total = manual.total_effort_minutes()
    assisted_total = assisted.total_effort_minutes()
    return {
        "case_id": manual.case_id,
        "assisted_condition": assisted.condition,
        "manual_total_minutes": manual_total,
        "assisted_total_minutes": assisted_total,
        "net_savings_minutes": manual_total - assisted_total,
        "order_control": {
            "manual_order_index": manual.order_index,
            "assisted_order_index": assisted.order_index,
            "manual_experience": manual.reviewer_experience_band,
            "assisted_experience": assisted.reviewer_experience_band,
        },
        "missed_impacts": {
            "manual": manual.quality["missed_impacts_count"],
            "assisted": assisted.quality["missed_impacts_count"],
        },
        "false_positives_investigated": {
            "manual": manual.quality["false_positives_investigated_count"],
            "assisted": assisted.quality["false_positives_investigated_count"],
        },
        "cost_per_completed_analysis": {
            "manual": manual.cost_per_analysis,
            "assisted": assisted.cost_per_analysis,
        },
    }
