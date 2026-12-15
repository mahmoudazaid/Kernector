"""Freeze + run-record + report contracts (PROTOCOL §14)."""

from __future__ import annotations

import pytest

from contracts.freeze import (
    FreezeContractError,
    RunRecordPins,
    validate_freeze_record,
    validate_run_record_pins,
)
from contracts.report import (
    ReportContractError,
    technical_go_status,
    validate_phase1_report,
)


def _full_pins(**overrides):
    base = {
        "config": "A",
        "adapter_version": "0.1.0",
        "dataset_sha256": "a" * 64,
        "commit_sha": "b" * 40,
        "working_tree_dirty": False,
        "model_id": "test-model",
        "model_version": "1",
        "prompt_content_hashes": {"impact_identification": "c" * 64},
        "decoding": {"temperature": 0.0, "top_p": 1.0, "max_tokens": 512},
        "retrieval_limit": 8,
        "assemble_token_budget": 4000,
        "case_set_version": "v0-synthetic",
        "gt_freeze_id": None,
        "cluster_key": "epic",
        "ci_method": "cluster_bootstrap",
    }
    base.update(overrides)
    return base


def test_run_record_pins_require_prompt_content_hashes() -> None:
    pins = _full_pins()
    del pins["prompt_content_hashes"]
    with pytest.raises(FreezeContractError, match="prompt_content_hashes"):
        validate_run_record_pins(pins)


def test_run_record_pins_reject_unknown_config() -> None:
    with pytest.raises(FreezeContractError, match="config"):
        validate_run_record_pins(_full_pins(config="Z"))


def test_run_record_identity_excludes_wall_clock() -> None:
    a = validate_run_record_pins(_full_pins())
    b = validate_run_record_pins(_full_pins())
    assert a.identity_hash() == b.identity_hash()
    assert isinstance(a, RunRecordPins)


def test_corpus_drift_blocks_approved_freeze() -> None:
    with pytest.raises(FreezeContractError, match="drift|reapproval|approved"):
        validate_freeze_record(
            {
                "freeze_id": "freeze-1",
                "status": "approved",
                "corpus_integrity_status": "corpus_hash_drift_awaiting_reapproval",
                "case_set_version": "v0",
                "gt_freeze_id": "gt-1",
                "cluster_key": "epic",
                "ci_method": "cluster_bootstrap",
                "pins": _full_pins(),
            }
        )


def test_approved_freeze_rejects_null_blank_required_fields() -> None:
    with pytest.raises(FreezeContractError, match="missing required"):
        validate_freeze_record(
            {
                "freeze_id": "freeze-1",
                "status": "approved",
                "corpus_integrity_status": "approved",
                "case_set_version": "",
                "gt_freeze_id": "gt-1",
                "cluster_key": "epic",
                "ci_method": "cluster_bootstrap",
                "pins": _full_pins(gt_freeze_id="gt-1"),
            }
        )


def test_approved_freeze_requires_gt_and_clean_matching_pins() -> None:
    with pytest.raises(FreezeContractError, match="gt_freeze_id"):
        validate_freeze_record(
            {
                "freeze_id": "freeze-1",
                "status": "approved",
                "corpus_integrity_status": "approved",
                "case_set_version": "v0",
                "gt_freeze_id": None,
                "cluster_key": "epic",
                "ci_method": "cluster_bootstrap",
                "pins": _full_pins(),
            }
        )
    with pytest.raises(FreezeContractError, match="working_tree_dirty"):
        validate_freeze_record(
            {
                "freeze_id": "freeze-1",
                "status": "approved",
                "corpus_integrity_status": "approved",
                "case_set_version": "v0",
                "gt_freeze_id": "gt-1",
                "cluster_key": "epic",
                "ci_method": "cluster_bootstrap",
                "pins": _full_pins(
                    gt_freeze_id="gt-1",
                    working_tree_dirty=True,
                    case_set_version="v0",
                ),
            }
        )
    record = validate_freeze_record(
        {
            "freeze_id": "freeze-1",
            "status": "approved",
            "corpus_integrity_status": "approved",
            "case_set_version": "v0",
            "gt_freeze_id": "gt-1",
            "cluster_key": "epic",
            "ci_method": "cluster_bootstrap",
            "pins": _full_pins(
                gt_freeze_id="gt-1",
                case_set_version="v0",
                working_tree_dirty=False,
            ),
        }
    )
    assert record.status == "approved"


def test_run_record_pins_reject_null_retrieval_limit() -> None:
    with pytest.raises(FreezeContractError, match="retrieval_limit"):
        validate_run_record_pins(_full_pins(retrieval_limit=None))


def test_draft_freeze_allows_drift_status() -> None:
    record = validate_freeze_record(
        {
            "freeze_id": "freeze-draft",
            "status": "draft",
            "corpus_integrity_status": "corpus_hash_drift_awaiting_reapproval",
            "case_set_version": "v0",
            "gt_freeze_id": None,
            "cluster_key": "epic",
            "ci_method": "cluster_bootstrap",
            "pins": _full_pins(),
        }
    )
    assert record.status == "draft"


def test_phase1_report_refuses_go_without_frozen_gt() -> None:
    report = validate_phase1_report(
        {
            "config": "A",
            "gt_status": "draft",
            "safety_hard_fail": False,
            "ci_method": "cluster_bootstrap",
            "cluster_key": "epic",
            "precision_ci_lower": 0.95,
            "recall_ci_lower": 0.90,
            "outcome": None,
        }
    )
    assert technical_go_status(report) == "blocked_awaiting_gt"


def test_phase1_report_refuses_go_on_safety_hard_fail() -> None:
    report = validate_phase1_report(
        {
            "config": "A",
            "gt_status": "frozen",
            "safety_hard_fail": True,
            "ci_method": "cluster_bootstrap",
            "cluster_key": "epic",
            "precision_ci_lower": 0.95,
            "recall_ci_lower": 0.90,
            "outcome": "GO",
        }
    )
    assert technical_go_status(report) != "GO"
    with pytest.raises(ReportContractError, match="safety"):
        technical_go_status(report, enforce=True)


def test_technical_go_conditional_when_sample_floors_unmet() -> None:
    report = validate_phase1_report(
        {
            "config": "A",
            "gt_status": "frozen",
            "safety_hard_fail": False,
            "ci_method": "cluster_bootstrap",
            "cluster_key": "epic",
            "precision_ci_lower": 0.95,
            "recall_ci_lower": 0.90,
            "outcome": "GO",
            "n_cases": 1,
            "n_clusters": 1,
            "dimensions": {
                "tests": {
                    "n_cases": 1,
                    "n_clusters": 1,
                    "meets_phase1_targets": False,
                }
            },
        }
    )
    assert technical_go_status(report) == "Conditional GO"


def test_technical_go_conditional_only_when_outcome_is_go() -> None:
    small = validate_phase1_report(
        {
            "config": "A",
            "gt_status": "frozen",
            "safety_hard_fail": False,
            "ci_method": "cluster_bootstrap",
            "cluster_key": "epic",
            "precision_ci_lower": 0.95,
            "recall_ci_lower": 0.90,
            "outcome": "Inconclusive",
            "n_cases": 1,
            "n_clusters": 1,
            "dimensions": {
                "tests": {
                    "n_cases": 1,
                    "n_clusters": 1,
                    "meets_phase1_targets": True,
                }
            },
        }
    )
    assert technical_go_status(small) == "Inconclusive"


def test_technical_go_rejects_go_without_dimensions() -> None:
    report = validate_phase1_report(
        {
            "config": "A",
            "gt_status": "frozen",
            "safety_hard_fail": False,
            "ci_method": "cluster_bootstrap",
            "cluster_key": "epic",
            "precision_ci_lower": 0.95,
            "recall_ci_lower": 0.90,
            "outcome": "GO",
            "n_cases": 30,
            "n_clusters": 5,
        }
    )
    assert technical_go_status(report) == "Exploratory"


def test_phase1_report_rejects_wilson_only_ci_method_for_go() -> None:
    with pytest.raises(ReportContractError, match="cluster_bootstrap"):
        validate_phase1_report(
            {
                "config": "A",
                "gt_status": "frozen",
                "safety_hard_fail": False,
                "ci_method": "wilson_adjusted",
                "cluster_key": "epic",
                "precision_ci_lower": 0.95,
                "recall_ci_lower": 0.90,
                "outcome": "GO",
            }
        )
