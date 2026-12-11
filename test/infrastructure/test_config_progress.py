"""OPERATION_PROGRESS_* settings: defaults, bounds, fail-startup (ADR 0019 §9)."""

from __future__ import annotations

import pytest

from infrastructure.config import load_settings

_KEYS = (
    "OPERATION_PROGRESS_MAX_RECORDS",
    "OPERATION_PROGRESS_RETENTION_SECONDS",
    "OPERATION_PROGRESS_STALE_RUNNING_SECONDS",
)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for key in _KEYS:
        monkeypatch.delenv(key, raising=False)
    return monkeypatch


def test_defaults_when_unset(env: pytest.MonkeyPatch) -> None:
    settings = load_settings()
    assert settings.operation_progress_max_records == 1000
    assert settings.operation_progress_retention_seconds == 900
    assert settings.operation_progress_stale_running_seconds == 7200


def test_explicit_values_within_bounds_are_loaded(env: pytest.MonkeyPatch) -> None:
    env.setenv("OPERATION_PROGRESS_MAX_RECORDS", "5")
    env.setenv("OPERATION_PROGRESS_RETENTION_SECONDS", "60")
    env.setenv("OPERATION_PROGRESS_STALE_RUNNING_SECONDS", "300")
    settings = load_settings()
    assert settings.operation_progress_max_records == 5
    assert settings.operation_progress_retention_seconds == 60
    assert settings.operation_progress_stale_running_seconds == 300


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("OPERATION_PROGRESS_MAX_RECORDS", "1"),
        ("OPERATION_PROGRESS_MAX_RECORDS", "100000"),
        ("OPERATION_PROGRESS_RETENTION_SECONDS", "86400"),
        ("OPERATION_PROGRESS_STALE_RUNNING_SECONDS", "86400"),
    ],
)
def test_inclusive_upper_and_lower_bounds_are_accepted(
    env: pytest.MonkeyPatch, key: str, value: str
) -> None:
    env.setenv(key, value)
    load_settings()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("OPERATION_PROGRESS_MAX_RECORDS", "0"),
        ("OPERATION_PROGRESS_MAX_RECORDS", "100001"),
        ("OPERATION_PROGRESS_MAX_RECORDS", "-3"),
        ("OPERATION_PROGRESS_MAX_RECORDS", "ten"),
        ("OPERATION_PROGRESS_MAX_RECORDS", "1.5"),
        ("OPERATION_PROGRESS_RETENTION_SECONDS", "59"),
        ("OPERATION_PROGRESS_RETENTION_SECONDS", "86401"),
        ("OPERATION_PROGRESS_RETENTION_SECONDS", ""),
        ("OPERATION_PROGRESS_STALE_RUNNING_SECONDS", "299"),
        ("OPERATION_PROGRESS_STALE_RUNNING_SECONDS", "86401"),
        ("OPERATION_PROGRESS_STALE_RUNNING_SECONDS", "two hours"),
    ],
)
def test_invalid_values_fail_settings_load(
    env: pytest.MonkeyPatch, key: str, value: str
) -> None:
    env.setenv(key, value)
    with pytest.raises(ValueError, match=key):
        load_settings()
