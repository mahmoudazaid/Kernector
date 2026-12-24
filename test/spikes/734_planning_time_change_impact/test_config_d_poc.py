"""Config D: standalone oasdiff change detection via landed ingest/compare."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from poc.config_d.runner import ConfigDRunnerError, run_config_d_case

_SPIKE_DOCS = Path(__file__).resolve().parents[3] / "docs" / "spikes" / "734-planning-time-change-impact"
_RUNNER = _SPIKE_DOCS / "poc" / "config_d" / "runner.py"

BASELINE = b'{"openapi":"3.0.0","info":{"title":"pets","version":"1.0.0"},"paths":{}}'
CANDIDATE = b'{"openapi":"3.0.0","info":{"title":"pets","version":"1.1.0"},"paths":{"/pets":{"get":{"responses":{"200":{"description":"ok"}}}}}}'


def _pins(**overrides: Any) -> dict[str, Any]:
    base = {
        "config": "D",
        "adapter_version": "0.1.0-d",
        "dataset_sha256": "a" * 64,
        "commit_sha": "b" * 40,
        "working_tree_dirty": False,
        "model_id": "none",
        "model_version": "none",
        "prompt_content_hashes": {},
        "decoding": {},
        "retrieval_limit": 0,
        "assemble_token_budget": 0,
        "case_set_version": "v0-synthetic",
        "gt_freeze_id": None,
        "cluster_key": "epic",
        "ci_method": "cluster_bootstrap",
    }
    base.update(overrides)
    return base


def _ingest(revision_id: str):
    def _fn(**kwargs: Any) -> dict[str, str]:
        assert "ground_truth" not in kwargs
        return {"revision_id": revision_id}

    return _fn


def _compare(**kwargs: Any) -> dict[str, Any]:
    assert "ground_truth" not in kwargs
    return {
        "availability": "available",
        "finding_count": 1,
        "change_ids": ["chg-1"],
        "baseline_revision_id": kwargs["baseline_revision_id"],
        "candidate_revision_id": kwargs["candidate_revision_id"],
    }


def test_config_d_requires_explicit_revision_pair() -> None:
    with pytest.raises(ConfigDRunnerError, match="revision"):
        run_config_d_case(
            case_id="case-d",
            pins=_pins(),
            contract_id="pets-api",
            baseline_bytes=b"",
            candidate_bytes=CANDIDATE,
            ingest_fn=_ingest("rev-base"),
            compare_fn=_compare,
        )


def test_config_d_fail_closed_without_runtime_when_uninjected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _unavailable() -> None:
        raise RuntimeError("Docker runtime unavailable")

    monkeypatch.setattr(
        "poc.config_d.runner.require_oasdiff_runtime",
        _unavailable,
    )
    with pytest.raises(ConfigDRunnerError, match="Docker|oasdiff|image|runtime"):
        run_config_d_case(
            case_id="case-d",
            pins=_pins(),
            contract_id="pets-api",
            baseline_bytes=BASELINE,
            candidate_bytes=CANDIDATE,
        )


def test_config_d_promptless_pins_emit_validated_prediction() -> None:
    result = run_config_d_case(
        case_id="case-d",
        pins=_pins(),
        contract_id="pets-api",
        baseline_bytes=BASELINE,
        candidate_bytes=CANDIDATE,
        ingest_fn=_ingest_pair(),
        compare_fn=_compare,
        evaluation_mode="exploratory",
    )
    assert result.prediction.config == "D"
    assert result.prediction.impacts == ()
    assert set(result.prediction.unsupported_dimensions) == {
        "work_items",
        "requirements",
        "tests",
        "conflicts",
    }
    assert result.acceptance_grade is False
    assert result.mode == "exploratory"
    assert result.contract_evidence["finding_count"] == 1
    assert "ground_truth" not in result.prediction.raw


def test_config_d_runner_source_never_reads_ground_truth() -> None:
    text = _RUNNER.read_text(encoding="utf-8")
    assert "ground_truth" not in text
    assert "offline_scorer" not in text


def _ingest_pair():
    ids = iter(("rev-base", "rev-cand"))

    def _fn(**kwargs: Any) -> dict[str, str]:
        assert "ground_truth" not in kwargs
        return {"revision_id": next(ids)}

    return _fn
