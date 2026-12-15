"""Config G stub runner — external toolchain only; never invents findings."""

from __future__ import annotations

from typing import Any

from contracts.freeze import ALLOWED_VARIANTS
from contracts.predictions import ImpactPrediction, validate_prediction


CORE_DIMENSIONS = (
    "work_items",
    "requirements",
    "tests",
    "conflicts",
)

DEFAULT_GAPS = (
    "external_toolchain_not_executed",
    "awaiting_graphify_claude_jira_mcp_access",
    "no_kernector_seams_by_design",
    "core_dimensions_unscored_until_external_run",
)


class ConfigGRunnerError(RuntimeError):
    """Raised when Config G is asked to fabricate results or use Kernector."""


def run_config_g_case(
    *,
    case_id: str,
    pins: dict[str, Any],
    execute_external: bool = False,
    variant: str | None = None,
) -> ImpactPrediction:
    """
    Return a fail-closed Config G prediction.

    When ``execute_external`` is False (default), pre-declare all core
    dimensions ``out_of_scope_dimensions`` so offline scoring stays unscored
    (0/0/0) rather than inventing FN recall from a non-executed toolchain.
    Live Graphify / Claude Code / Jira MCP execution is out of band for this
    stub and must not be simulated.
    """
    if pins.get("config") != "G":
        raise ConfigGRunnerError("Config G runner requires pins.config == 'G'")

    if variant is not None and variant not in ALLOWED_VARIANTS:
        raise ConfigGRunnerError(
            f"unknown Config G variant {variant!r}; "
            f"allowed: {sorted(ALLOWED_VARIANTS)}"
        )

    if execute_external:
        raise ConfigGRunnerError(
            "live Graphify/Claude Code/Jira MCP execution is not wired; "
            "do not simulate unavailable integrations"
        )

    gaps = list(DEFAULT_GAPS)
    pins_out = dict(pins)
    if variant == "oasdiff":
        gaps.append("g_plus_oasdiff_variant_not_executed")
        pins_out["variant"] = "oasdiff"

    return validate_prediction(
        {
            "case_id": case_id,
            "config": "G",
            "adapter_version": str(pins_out.get("adapter_version", "0.1.0-g-stub")),
            "pins": pins_out,
            "impacts": [],
            "abstained_dimensions": [],
            "unsupported_dimensions": [],
            "out_of_scope_dimensions": list(CORE_DIMENSIONS),
            "no_impact": False,
            "product_gaps": gaps,
        }
    )
