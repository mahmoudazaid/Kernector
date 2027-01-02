"""Config G live adapter stays fail-closed without a recorded external session."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from poc.config_g.runner import ConfigGRunnerError, run_config_g_case

_RUNNER = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "spikes"
    / "734-planning-time-change-impact"
    / "poc"
    / "config_g"
    / "runner.py"
)


def _pins(**overrides):
    base = {
        "config": "G",
        "adapter_version": "0.1.0-g-stub",
        "prompt_content_hashes": {"external_agent_session": "d" * 64},
    }
    base.update(overrides)
    return base


def test_g_live_path_fail_closed_without_recorded_session() -> None:
    with pytest.raises(ConfigGRunnerError, match="session|not wired|simulate"):
        run_config_g_case(
            case_id="case-g",
            pins=_pins(),
            execute_external=True,
            external_session=None,
        )


def test_g_live_path_fail_closed_with_incomplete_session_record() -> None:
    with pytest.raises(ConfigGRunnerError, match="session|Graphify|Claude|Jira"):
        run_config_g_case(
            case_id="case-g",
            pins=_pins(),
            execute_external=True,
            external_session={"graphify_mcp": True},
        )


def test_g_stub_default_still_unexecuted() -> None:
    pred = run_config_g_case(case_id="case-g", pins=_pins())
    assert "external_toolchain_not_executed" in pred.product_gaps
    assert pred.impacts == ()


def test_config_g_runner_still_forbids_kernector_imports() -> None:
    tree = ast.parse(_RUNNER.read_text(encoding="utf-8"))
    forbidden = {"application", "composition", "domain", "infrastructure", "packs"}
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name.split(".", 1)[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module.split(".", 1)[0]]
        for name in names:
            assert name not in forbidden, name
