"""Predictor isolation / temporal leakage guards for #608."""

from __future__ import annotations

from pathlib import Path


FORBIDDEN_PREDICTOR_SEGMENTS = frozenset(
    {
        "ground_truth",
        "post_merge_diff",
        "outcome_metadata",
        "scores",
        "decision",
    }
)


class LeakageError(ValueError):
    """Raised when a predictor path violates isolation rules."""


def assert_predictor_path_allowed(path: str | Path) -> None:
    """Fail closed if a predictor opens GT, post-merge diffs, or outcomes."""
    parts = {p.lower() for p in Path(path).parts}
    hit = parts & FORBIDDEN_PREDICTOR_SEGMENTS
    if hit:
        raise LeakageError(
            f"predictor must not open forbidden path segments {sorted(hit)}: {path}"
        )


def assert_planning_time_payload(payload: dict) -> None:
    """Reject payloads that leak future outcomes into predictors."""
    if not isinstance(payload, dict):
        raise LeakageError("planning-time payload must be an object")
    forbidden_keys = {
        "changed_files",
        "merge_commit",
        "ground_truth",
        "post_merge_diff",
        "scores",
        "decision_label",
        "outcome",
    }
    present = forbidden_keys & set(payload)
    if present:
        raise LeakageError(
            f"planning-time payload contains forbidden keys: {sorted(present)}"
        )
    required = {"case_id", "planning_story", "producer_pre_sha", "consumer_pre_sha"}
    missing = required - set(payload)
    if missing:
        raise LeakageError(f"planning-time payload missing keys: {sorted(missing)}")
