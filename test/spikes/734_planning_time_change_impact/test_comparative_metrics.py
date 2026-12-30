"""Contract tests for comparative_metrics value rules."""

from __future__ import annotations

import pytest

from contracts.comparative_metrics import (
    COMPARATIVE_METRIC_KEYS,
    ComparativeMetricsError,
    validate_comparative_metrics,
)


def _base_rows() -> dict:
    return {
        key: {"status": "not_measured", "notes": "n/a"}
        for key in COMPARATIVE_METRIC_KEYS
    }


def test_measured_requires_non_empty_value() -> None:
    raw = _base_rows()
    raw["setup_time"] = {"status": "measured", "value": 12.5, "notes": "timed"}
    assert validate_comparative_metrics(raw)["setup_time"]["value"] == 12.5


@pytest.mark.parametrize("value", [None, ""])
def test_measured_rejects_null_or_empty_value(value: object) -> None:
    raw = _base_rows()
    raw["setup_time"] = {"status": "measured", "value": value, "notes": "bad"}
    with pytest.raises(ComparativeMetricsError, match="non-empty value"):
        validate_comparative_metrics(raw)


def test_measured_rejects_missing_value_key() -> None:
    raw = _base_rows()
    raw["setup_time"] = {"status": "measured", "notes": "missing value"}
    with pytest.raises(ComparativeMetricsError, match="non-empty value"):
        validate_comparative_metrics(raw)


@pytest.mark.parametrize("status", ["not_measured", "unsupported", "blocked"])
def test_non_measured_rejects_value(status: str) -> None:
    raw = _base_rows()
    raw["setup_time"] = {"status": status, "value": 3, "notes": "bad"}
    with pytest.raises(ComparativeMetricsError, match="must not include a value"):
        validate_comparative_metrics(raw)


@pytest.mark.parametrize("status", ["not_measured", "unsupported", "blocked"])
def test_non_measured_allows_absent_or_null_value(status: str) -> None:
    raw = _base_rows()
    raw["setup_time"] = {"status": status, "notes": "ok"}
    validate_comparative_metrics(raw)
    raw["setup_time"] = {"status": status, "value": None, "notes": "ok"}
    validate_comparative_metrics(raw)
