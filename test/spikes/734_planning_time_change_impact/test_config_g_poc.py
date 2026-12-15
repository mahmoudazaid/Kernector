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


def test_stub_marks_core_dimensions_unsupported_when_not_executed() -> None:
    pred = run_config_g_case(case_id="case-g", pins=_pins())
    assert pred.config == "G"
    assert pred.impacts == ()
    assert pred.out_of_scope_dimensions == ()
    assert set(pred.unsupported_dimensions) == {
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


def test_pins_variant_oasdiff_records_gap() -> None:
    pred = run_config_g_case(
        case_id="case-g-pins-oasdiff",
        pins=_pins(variant="oasdiff"),
    )
    assert "g_plus_oasdiff_variant_not_executed" in pred.product_gaps
    assert pred.pins.get("variant") == "oasdiff"


def test_pins_unknown_variant_rejected() -> None:
    with pytest.raises(ConfigGRunnerError, match="unknown Config G variant"):
        run_config_g_case(case_id="case-g", pins=_pins(variant="oasdif"))


def test_variant_arg_pins_mismatch_rejected() -> None:
    with pytest.raises(ConfigGRunnerError, match="variant mismatch"):
        run_config_g_case(
            case_id="case-g",
            pins=_pins(variant="oasdiff"),
            variant="something-else",
        )


def test_variant_none_arg_uses_pins() -> None:
    pred = run_config_g_case(
        case_id="case-g-pins-only",
        pins=_pins(variant="oasdiff"),
        variant=None,
    )
    assert pred.pins.get("variant") == "oasdiff"
    assert "g_plus_oasdiff_variant_not_executed" in pred.product_gaps


def test_unknown_variant_rejected() -> None:
    with pytest.raises(ConfigGRunnerError, match="unknown Config G variant"):
        run_config_g_case(case_id="case-g", pins=_pins(), variant="oasdif")


def test_wrong_config_letter_rejected() -> None:
    with pytest.raises(ConfigGRunnerError, match="pins.config"):
        run_config_g_case(case_id="case-g", pins=_pins(config="A"))
