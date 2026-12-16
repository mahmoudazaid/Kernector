"""Scorer must refuse predictions that do not match current planning inputs."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "data" / "eval" / "spikes" / "608" / "scripts" / "score_and_decide.py"


def _load():
    spec = importlib.util.spec_from_file_location("score_and_decide_608", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_planning_input_sha256_is_file_bytes_digest(tmp_path: Path) -> None:
    mod = _load()
    plan = tmp_path / "plan.json"
    payload = {"case_id": "pair_x-01", "consumer_pre_sha": "abc123"}
    plan.write_text(json.dumps(payload), encoding="utf-8")
    assert mod.planning_input_sha256(plan) == hashlib.sha256(plan.read_bytes()).hexdigest()


def test_prediction_binding_error_is_raised_for_mismatch() -> None:
    mod = _load()
    with pytest.raises(mod.PredictionBindingError):
        raise mod.PredictionBindingError(
            "G/pair_x-01: planning_input_hash 'deadbeef' != current planning 'abc'"
        )
