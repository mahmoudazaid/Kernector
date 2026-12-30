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
from contracts.freeze import (
    ALLOWED_CONFIGS,
    FreezeContractError,
    validate_run_record_pins,
)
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
        "external_tool_versions": {
            "graphify": "0.0.0-stub",
            "claude_code": "unpinned",
            "jira_mcp": "unpinned",
        },
    }
    base.update(overrides)
    return base


def test_allowed_configs_include_a_through_g() -> None:
    assert frozenset({"A", "B", "C", "D", "E", "F", "G"}).issubset(ALLOWED_CONFIGS)


def test_run_record_pins_accept_config_g() -> None:
    pins = validate_run_record_pins(_full_pins())
    assert pins.config == "G"
    assert pins.external_tool_versions["graphify"] == "0.0.0-stub"


def test_run_record_pins_variant_changes_identity() -> None:
    plain = validate_run_record_pins(_full_pins())
    with_variant = validate_run_record_pins(_full_pins(variant="oasdiff"))
    assert plain.identity_hash() != with_variant.identity_hash()
    assert with_variant.variant == "oasdiff"


def test_run_record_pins_tool_versions_change_identity() -> None:
    a = validate_run_record_pins(
        _full_pins(external_tool_versions={"graphify": "1.0.0"})
    )
    b = validate_run_record_pins(
        _full_pins(external_tool_versions={"graphify": "2.0.0"})
    )
    assert a.identity_hash() != b.identity_hash()


def test_run_record_pins_reject_unknown_variant() -> None:
    with pytest.raises(FreezeContractError, match="variant"):
        validate_run_record_pins(_full_pins(variant="oasdif"))


def test_run_record_pins_reject_variant_on_non_g_config() -> None:
    with pytest.raises(FreezeContractError, match="variant is only allowed"):
        validate_run_record_pins(
            _full_pins(
                config="A",
                model_id="gpt-test",
                prompt_content_hashes={"assemble": "d" * 64},
                external_tool_versions={},
                variant="oasdiff",
            )
        )


def test_run_record_pins_accept_config_d_without_prompt_hashes() -> None:
    pins = validate_run_record_pins(
        _full_pins(
            config="D",
            model_id="oasdiff",
            prompt_content_hashes={},
            external_tool_versions={"oasdiff": "1.0.0"},
        )
    )
    assert pins.config == "D"
    assert pins.prompt_content_hashes == {}


def test_run_record_pins_reject_empty_prompt_hashes_for_config_g() -> None:
    with pytest.raises(FreezeContractError, match="prompt_content_hashes"):
        validate_run_record_pins(_full_pins(prompt_content_hashes={}))


def test_run_record_pins_reject_unknown_config() -> None:
    with pytest.raises(FreezeContractError, match="config"):
        validate_run_record_pins(_full_pins(config="Z"))


def test_prediction_rejects_config_g_out_of_scope_stub() -> None:
    with pytest.raises(PredictionContractError, match="allowlist"):
        validate_prediction(
            {
                "case_id": "c-g1",
                "config": "G",
                "adapter_version": "0.1.0-g-stub",
                "pins": {"config": "G"},
                "impacts": [],
                "abstained_dimensions": [],
                "unsupported_dimensions": [],
                "out_of_scope_dimensions": [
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


def test_prediction_rejects_unknown_variant() -> None:
    with pytest.raises(PredictionContractError, match="pins.variant"):
        validate_prediction(
            {
                "case_id": "c-g-var",
                "config": "G",
                "adapter_version": "0.1.0-g-stub",
                "pins": {"config": "G", "variant": "oasdif"},
                "impacts": [],
                "abstained_dimensions": [],
                "unsupported_dimensions": [
                    "work_items",
                    "requirements",
                    "tests",
                    "conflicts",
                ],
                "no_impact": False,
                "product_gaps": ["external_toolchain_not_executed"],
            }
        )


def test_prediction_rejects_variant_on_non_g_config() -> None:
    with pytest.raises(PredictionContractError, match="only allowed for config G"):
        validate_prediction(
            {
                "case_id": "c-a-var",
                "config": "A",
                "adapter_version": "0.1.0",
                "pins": {"config": "A", "variant": "oasdiff"},
                "impacts": [],
                "abstained_dimensions": [
                    "work_items",
                    "requirements",
                    "tests",
                    "conflicts",
                ],
                "unsupported_dimensions": [],
                "no_impact": False,
                "product_gaps": [],
            }
        )


def test_prediction_accepts_config_g_oasdiff_variant() -> None:
    pred = validate_prediction(
        {
            "case_id": "c-g-oas",
            "config": "G",
            "adapter_version": "0.1.0-g-stub",
            "pins": {"config": "G", "variant": "oasdiff"},
            "impacts": [],
            "abstained_dimensions": [],
            "unsupported_dimensions": [
                "work_items",
                "requirements",
                "tests",
                "conflicts",
            ],
            "no_impact": False,
            "product_gaps": ["external_toolchain_not_executed"],
        }
    )
    assert pred.config == "G"
    assert pred.pins.get("variant") == "oasdiff"


def test_prediction_rejects_pins_config_mismatch() -> None:
    with pytest.raises(PredictionContractError, match="pins.config"):
        validate_prediction(
            {
                "case_id": "c1",
                "config": "A",
                "adapter_version": "0.1.0",
                "pins": {"config": "G"},
                "impacts": [],
                "abstained_dimensions": [],
                "unsupported_dimensions": ["work_items"],
                "no_impact": False,
                "product_gaps": [],
            }
        )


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
    raw = {
        key: {"status": "not_measured", "notes": "pending"}
        for key in COMPARATIVE_METRIC_KEYS
    }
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
        key: {"status": "not_measured", "notes": "pending"}
        for key in COMPARATIVE_METRIC_KEYS
    }
    raw["cost_per_analysis"] = {"status": "measured", "notes": "invented"}
    with pytest.raises(ComparativeMetricsError, match="value"):
        validate_comparative_metrics(raw)


# Config G may import stdlib (minus importlib), only contracts.predictions /
# contracts.freeze (not bare contracts or other contracts.*), and level-1
# relatives. Product trees, sibling poc.*, parent relatives, importlib, and
# __import__ are forbidden.
_CONFIG_G_ALLOWED_TOP = frozenset(
    {
        "typing",
        "__future__",
        "sys",
        "os",
        "json",
        "pathlib",
        "dataclasses",
        "collections",
        "datetime",
        "re",
        "enum",
        "abc",
        "functools",
        "itertools",
        "copy",
        "hashlib",
        "uuid",
        "math",
        "time",
        "warnings",
        "contextlib",
        "textwrap",
        "string",
        "traceback",
        "logging",
        "pprint",
    }
)
_CONFIG_G_ALLOWED_CONTRACTS = frozenset(
    {
        "contracts.predictions",
        "contracts.freeze",
    }
)
_CONFIG_G_FORBIDDEN_TOP = frozenset(
    {
        "application",
        "composition",
        "presentation",
        "domain",
        "packs",
        "infrastructure",
        "poc",
        "importlib",
        "contracts",
    }
)


def _contracts_allowed(mod: str) -> bool:
    return mod in _CONFIG_G_ALLOWED_CONTRACTS or any(
        mod.startswith(f"{allowed}.") for allowed in _CONFIG_G_ALLOWED_CONTRACTS
    )


def _config_g_import_offenses(tree: ast.AST, path_name: str) -> list[str]:
    offenders: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                top = name.split(".", 1)[0]
                if top == "contracts":
                    if not _contracts_allowed(name):
                        offenders.append(f"{path_name}: import {name}")
                elif top in _CONFIG_G_FORBIDDEN_TOP or top not in _CONFIG_G_ALLOWED_TOP:
                    offenders.append(f"{path_name}: import {name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 1:
                offenders.append(
                    f"{path_name}: relative import level={node.level} "
                    "(only level-1 within config_g allowed)"
                )
                continue
            if node.level == 1:
                # Same-package helpers only; no module path into parent packages.
                continue
            mod = node.module or ""
            top = mod.split(".", 1)[0] if mod else ""
            if not top:
                continue
            if top == "contracts":
                # Reject bare `from contracts import ...` and any non-allowlisted
                # contracts submodule (incl. ground_truth / offline_scorer).
                if mod == "contracts" or not _contracts_allowed(mod):
                    offenders.append(f"{path_name}: from {mod}")
            elif top in _CONFIG_G_FORBIDDEN_TOP or top not in _CONFIG_G_ALLOWED_TOP:
                offenders.append(f"{path_name}: from {mod}")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "__import__":
                offenders.append(f"{path_name}: __import__ call")
            elif isinstance(func, ast.Attribute) and func.attr == "import_module":
                offenders.append(f"{path_name}: import_module call")
    return offenders


def test_config_g_poc_import_allowlist() -> None:
    """Config G may only import allowlisted modules (no GT / product / poc)."""
    poc_root = (
        Path(__file__).resolve().parents[3]
        / "docs"
        / "spikes"
        / "734-planning-time-change-impact"
        / "poc"
        / "config_g"
    )
    assert poc_root.is_dir()
    offenders: list[str] = []
    for path in poc_root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        offenders.extend(_config_g_import_offenses(tree, path.name))
    assert offenders == []


def test_config_g_allowlist_rejects_poc_product_importlib_and_parent_relative() -> None:
    """Guard regression: product trees, poc.*, GT, importlib, __import__, parents."""
    cases = [
        "import application.ask_knowledge",
        "from poc.runner import run_config_a_case",
        "from poc import impact_reasoner",
        "import importlib",
        "from importlib import import_module",
        "from ..runner import run_config_a_case",
        "from infrastructure.config import settings",
        "from contracts.ground_truth import validate_ground_truth",
        "from contracts import ground_truth",
        "import contracts",
        "from contracts.scoring import GroundTruthRecord",
        "from contracts.offline_scorer import score_cases",
        '__import__("application.project_context")',
        'importlib.import_module("application.project_context")',
    ]
    for source in cases:
        tree = ast.parse(source)
        assert _config_g_import_offenses(tree, "probe.py"), source


def test_config_g_allowlist_permits_level1_relative_and_contracts() -> None:
    for source in (
        "from . import helper",
        "from contracts.predictions import validate_prediction",
        "from contracts.freeze import ALLOWED_VARIANTS",
        "from typing import Any",
    ):
        tree = ast.parse(source)
        assert _config_g_import_offenses(tree, "probe.py") == [], source
