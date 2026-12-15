"""Config G stub: fail-closed, no fabricated impacts, optional oasdiff variant."""

from __future__ import annotations

import pytest

from poc.config_g.runner import ConfigGRunnerError, run_config_g_case


def _pins(**overrides):
    base = {
        "config": "G",
        "adapter_version": "0.1.0-g-stub",
        "prompt_content_hashes": {"external_agent_session": "d" * 64},
    }
    base.update(overrides)
    return base


def test_stub_marks_core_dimensions_out_of_scope_when_not_executed() -> None:
    pred = run_config_g_case(case_id="case-g", pins=_pins())
    assert pred.config == "G"
    assert pred.impacts == ()
    assert pred.unsupported_dimensions == ()
    assert set(pred.out_of_scope_dimensions) == {
        "work_items",
        "requirements",
        "tests",
        "conflicts",
    }
    assert "external_toolchain_not_executed" in pred.product_gaps


def test_stub_rejects_execute_external_simulation() -> None:
    with pytest.raises(ConfigGRunnerError, match="not wired|simulate"):
        run_config_g_case(
            case_id="case-g",
            pins=_pins(),
            execute_external=True,
        )


def test_oasdiff_variant_records_gap_and_pin() -> None:
    pred = run_config_g_case(
        case_id="case-g-oasdiff",
        pins=_pins(),
        variant="oasdiff",
    )
    assert "g_plus_oasdiff_variant_not_executed" in pred.product_gaps
    assert pred.pins.get("variant") == "oasdiff"
    assert pred.impacts == ()


def test_unknown_variant_rejected() -> None:
    with pytest.raises(ConfigGRunnerError, match="unknown Config G variant"):
        run_config_g_case(case_id="case-g", pins=_pins(), variant="oasdif")


def test_wrong_config_letter_rejected() -> None:
    with pytest.raises(ConfigGRunnerError, match="pins.config"):
        run_config_g_case(case_id="case-g", pins=_pins(config="A"))
