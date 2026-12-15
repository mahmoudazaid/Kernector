"""PROTOCOL §11 manual baseline schema + synthetic fixture tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from contracts.manual_baseline import (
    ManualBaselineContractError,
    summarize_pair,
    validate_manual_baseline_record,
)


FIXTURES = Path(__file__).parent / "fixtures" / "manual_baseline"


def _valid(**overrides):
    base = {
        "record_id": "mb-synth-001-manual",
        "case_id": "synth-case-001",
        "reviewer_id": "rev-a",
        "condition": "manual",
        "order_index": 0,
        "reviewer_experience_band": "intermediate",
        "timings_minutes": {
            "impact_analysis": 45.0,
            "verification_correction": 10.0,
            "missed_impact_investigation": 5.0,
            "false_positive_investigation": 2.0,
        },
        "quality": {
            "missed_impacts_count": 1,
            "false_positives_investigated_count": 0,
        },
        "cost_per_analysis": 120.0,
        "notes": "synthetic",
    }
    base.update(overrides)
    return base


def test_validate_manual_baseline_record() -> None:
    record = validate_manual_baseline_record(_valid())
    assert record.condition == "manual"
    assert record.total_effort_minutes() == 62.0


def test_missing_timing_key_fails() -> None:
    raw = _valid()
    del raw["timings_minutes"]["verification_correction"]
    with pytest.raises(ManualBaselineContractError, match="timings_minutes"):
        validate_manual_baseline_record(raw)


def test_invalid_condition_fails() -> None:
    with pytest.raises(ManualBaselineContractError, match="condition"):
        validate_manual_baseline_record(_valid(condition="llm_judge"))


def test_config_g_assisted_condition_accepted() -> None:
    record = validate_manual_baseline_record(
        _valid(
            record_id="mb-synth-001-config-g",
            condition="config_g_assisted",
            order_index=2,
        )
    )
    assert record.condition == "config_g_assisted"


def test_summarize_pair_net_savings() -> None:
    manual = validate_manual_baseline_record(_valid())
    assisted = validate_manual_baseline_record(
        _valid(
            record_id="mb-synth-001-assisted",
            condition="kernector_assisted",
            order_index=1,
            timings_minutes={
                "impact_analysis": 20.0,
                "verification_correction": 8.0,
                "missed_impact_investigation": 3.0,
                "false_positive_investigation": 4.0,
            },
            quality={
                "missed_impacts_count": 0,
                "false_positives_investigated_count": 1,
            },
            cost_per_analysis=80.0,
        )
    )
    summary = summarize_pair(manual, assisted)
    assert summary["net_savings_minutes"] == pytest.approx(27.0)
    assert summary["assisted_condition"] == "kernector_assisted"
    assert summary["order_control"]["manual_order_index"] == 0
    assert summary["order_control"]["assisted_order_index"] == 1


def test_summarize_pair_config_g_assisted() -> None:
    manual = validate_manual_baseline_record(_valid())
    assisted = validate_manual_baseline_record(
        _valid(
            record_id="mb-synth-001-config-g",
            condition="config_g_assisted",
            order_index=2,
            timings_minutes={
                "impact_analysis": 25.0,
                "verification_correction": 9.0,
                "missed_impact_investigation": 4.0,
                "false_positive_investigation": 3.0,
            },
            quality={
                "missed_impacts_count": 0,
                "false_positives_investigated_count": 1,
            },
            cost_per_analysis=90.0,
        )
    )
    summary = summarize_pair(manual, assisted)
    assert summary["assisted_condition"] == "config_g_assisted"
    assert summary["net_savings_minutes"] == pytest.approx(21.0)


def test_synthetic_fixture_files_validate() -> None:
    for path in sorted(FIXTURES.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        validate_manual_baseline_record(raw)
