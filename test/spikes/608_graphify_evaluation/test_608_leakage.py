"""Seam 2: predictors cannot open GT / post-merge / outcomes."""

from __future__ import annotations

import pytest

from spike608_contracts.leakage import (
    LeakageError,
    assert_planning_time_payload,
    assert_predictor_path_allowed,
)


def test_predictor_cannot_open_ground_truth() -> None:
    with pytest.raises(LeakageError, match="ground_truth"):
        assert_predictor_path_allowed("data/eval/spikes/608/ground_truth/case.json")


def test_predictor_can_open_cases() -> None:
    assert_predictor_path_allowed("data/eval/spikes/608/cases/planning/c1.json")


def test_planning_payload_rejects_changed_files() -> None:
    with pytest.raises(LeakageError, match="forbidden keys"):
        assert_planning_time_payload(
            {
                "case_id": "c1",
                "planning_story": "add endpoint",
                "producer_pre_sha": "abc",
                "consumer_pre_sha": "def",
                "changed_files": ["x.py"],
            }
        )


def test_planning_payload_requires_core_fields() -> None:
    with pytest.raises(LeakageError, match="missing keys"):
        assert_planning_time_payload({"case_id": "c1"})
