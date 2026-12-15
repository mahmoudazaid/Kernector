"""Config G (external toolchain) matrix + comparative metrics contracts."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from contracts.comparative_metrics import (
    COMPARATIVE_METRIC_KEYS,
    ComparativeMetricsError,
    validate_comparative_metrics,
)
from contracts.freeze import ALLOWED_CONFIGS, FreezeContractError, validate_run_record_pins
from contracts.predictions import PredictionContractError, validate_prediction
from contracts.report import ReportContractError, validate_phase1_report


def _full_pins(**overrides):
    base = {
        "config": "G",
        "adapter_version": "0.1.0-g-stub",
        "dataset_sha256": "a" * 64,
        "commit_sha": "b" * 40,
        "working_tree_dirty": False,
        "model_id": "claude-code",
        "model_version": "unpinned",
        "prompt_content_hashes": {"external_agent_session": "c" * 64},
        "decoding": {"temperature": 0.0, "top_p": 1.0, "max_tokens": 0},
        "retrieval_limit": 0,
        "assemble_token_budget": 0,
        "case_set_version": "v0-synthetic",
        "gt_freeze_id": None,
        "cluster_key": "epic",
        "ci_method": "cluster_bootstrap",
    }
    base.update(overrides)
    return base


def test_allowed_configs_include_a_through_g() -> None:
    assert frozenset({"A", "B", "C", "D", "E", "F", "G"}).issubset(ALLOWED_CONFIGS)


def test_run_record_pins_accept_config_g() -> None:
    pins = validate_run_record_pins(_full_pins())
    assert pins.config == "G"


def test_run_record_pins_accept_config_d() -> None:
    pins = validate_run_record_pins(_full_pins(config="D", model_id="oasdiff"))
    assert pins.config == "D"


def test_run_record_pins_reject_unknown_config() -> None:
    with pytest.raises(FreezeContractError, match="config"):
        validate_run_record_pins(_full_pins(config="Z"))


def test_prediction_accepts_config_g_unsupported_stub() -> None:
    pred = validate_prediction(
        {
            "case_id": "c-g1",
            "config": "G",
            "adapter_version": "0.1.0-g-stub",
            "pins": {"config": "G"},
            "impacts": [],
            "abstained_dimensions": [],
            "unsupported_dimensions": [
                "work_items",
                "requirements",
                "tests",
                "conflicts",
            ],
            "no_impact": False,
            "product_gaps": [
                "external_toolchain_not_executed",
                "awaiting_graphify_claude_jira_mcp_access",
            ],
        }
    )
    assert pred.config == "G"
    assert "work_items" in pred.unsupported_dimensions


def test_prediction_rejects_unknown_config_letter() -> None:
    with pytest.raises(PredictionContractError, match="config"):
        validate_prediction(
            {
                "case_id": "c1",
                "config": "Z",
                "adapter_version": "0.1.0",
                "pins": {},
                "impacts": [],
                "abstained_dimensions": [],
                "unsupported_dimensions": ["work_items"],
                "no_impact": False,
                "product_gaps": [],
            }
        )


def test_phase1_report_accepts_config_g() -> None:
    report = validate_phase1_report(
        {
            "config": "G",
            "gt_status": "absent",
            "safety_hard_fail": False,
            "ci_method": "cluster_bootstrap",
            "cluster_key": "epic",
            "outcome": None,
        }
    )
    assert report.config == "G"


def test_phase1_report_rejects_unknown_config() -> None:
    with pytest.raises(ReportContractError, match="config"):
        validate_phase1_report(
            {
                "config": "Z",
                "gt_status": "absent",
                "safety_hard_fail": False,
                "ci_method": "cluster_bootstrap",
                "cluster_key": "epic",
            }
        )


def test_comparative_metrics_require_all_commercial_keys() -> None:
    raw = {key: {"status": "not_measured", "notes": "pending"} for key in COMPARATIVE_METRIC_KEYS}
    validated = validate_comparative_metrics(raw)
    assert set(validated.keys()) == set(COMPARATIVE_METRIC_KEYS)


def test_comparative_metrics_reject_missing_key() -> None:
    raw = {
        key: {"status": "not_measured", "notes": "pending"}
        for key in COMPARATIVE_METRIC_KEYS
        if key != "setup_time"
    }
    with pytest.raises(ComparativeMetricsError, match="setup_time"):
        validate_comparative_metrics(raw)


def test_comparative_metrics_reject_fabricated_measured_without_value() -> None:
    raw = {
        key: {"status": "not_measured", "notes": "pending"} for key in COMPARATIVE_METRIC_KEYS
    }
    raw["cost_per_analysis"] = {"status": "measured", "notes": "invented"}
    with pytest.raises(ComparativeMetricsError, match="value"):
        validate_comparative_metrics(raw)


def test_config_g_poc_does_not_import_kernector_product() -> None:
    poc_root = (
        Path(__file__).resolve().parents[3]
        / "docs"
        / "spikes"
        / "734-planning-time-change-impact"
        / "poc"
        / "config_g"
    )
    assert poc_root.is_dir()
    forbidden_prefixes = (
        "application",
        "composition",
        "presentation",
        "domain",
        "packs",
        "infrastructure",
    )
    offenders: list[str] = []
    for path in poc_root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top in forbidden_prefixes:
                        offenders.append(f"{path.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                top = mod.split(".", 1)[0] if mod else ""
                if top in forbidden_prefixes:
                    offenders.append(f"{path.name}: from {mod}")
    assert offenders == []
