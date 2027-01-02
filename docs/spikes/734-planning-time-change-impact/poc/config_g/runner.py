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


def _normalize_variant(value: Any) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def _resolve_variant(
    *,
    pins: dict[str, Any],
    variant: str | None,
) -> str | None:
    """Resolve variant from the explicit arg and pins; reject mismatches."""
    arg_variant = _normalize_variant(variant)
    pins_variant = _normalize_variant(pins.get("variant"))
    if (
        arg_variant is not None
        and pins_variant is not None
        and arg_variant != pins_variant
    ):
        raise ConfigGRunnerError(
            f"variant mismatch: argument={arg_variant!r} "
            f"pins.variant={pins_variant!r}"
        )
    resolved = arg_variant if arg_variant is not None else pins_variant
    if resolved is not None and resolved not in ALLOWED_VARIANTS:
        raise ConfigGRunnerError(
            f"unknown Config G variant {resolved!r}; "
            f"allowed: {sorted(ALLOWED_VARIANTS)}"
        )
    return resolved


REQUIRED_SESSION_KEYS = ("graphify_mcp", "claude_code", "jira_mcp")


def _require_recorded_session(session: dict[str, Any] | None) -> None:
    if not isinstance(session, dict):
        raise ConfigGRunnerError(
            "live Config G requires a recorded Graphify/Claude/Jira MCP session; "
            "execution is not wired; do not simulate unavailable integrations"
        )
    missing = [
        key
        for key in REQUIRED_SESSION_KEYS
        if session.get(key) in (None, False, "", {})
    ]
    if missing:
        raise ConfigGRunnerError(
            "incomplete external session record; missing "
            f"{missing}: Graphify MCP, Claude Code, and Jira MCP are required"
        )


def run_config_g_case(
    *,
    case_id: str,
    pins: dict[str, Any],
    execute_external: bool = False,
    variant: str | None = None,
    external_session: dict[str, Any] | None = None,
) -> ImpactPrediction:
    """
    Return a fail-closed Config G prediction.

    When ``execute_external`` is False (default), mark all core dimensions
    ``unsupported_dimensions`` so offline scoring rejects the unexecuted
    stub (``external_toolchain_not_executed``) rather than treating it as a
    measured run. Live Graphify / Claude Code / Jira MCP execution is out of
    band for this stub and must not be simulated.

    Args:
        case_id (str): Evaluation case identity.
        pins (dict[str, Any]): Config G pins.
        execute_external (bool): Request the live adapter path.
        variant (str | None): Optional ``oasdiff`` variant.
        external_session (dict[str, Any] | None): Recorded external session.

    Returns:
        ImpactPrediction: Unexecuted fail-closed prediction when the stub runs.

    Raises:
        ConfigGRunnerError: Live path requested or Kernector simulation attempted.
    """
    if pins.get("config") != "G":
        raise ConfigGRunnerError("Config G runner requires pins.config == 'G'")

    resolved_variant = _resolve_variant(pins=pins, variant=variant)

    if execute_external:
        _require_recorded_session(external_session)
        raise ConfigGRunnerError(
            "live Graphify/Claude Code/Jira MCP execution is not wired; "
            "do not simulate unavailable integrations"
        )

    gaps = list(DEFAULT_GAPS)
    pins_out = dict(pins)
    if resolved_variant == "oasdiff":
        gaps.append("g_plus_oasdiff_variant_not_executed")
        pins_out["variant"] = "oasdiff"
    elif "variant" in pins_out and not pins_out["variant"]:
        pins_out.pop("variant", None)

    return validate_prediction(
        {
            "case_id": case_id,
            "config": "G",
            "adapter_version": str(pins_out.get("adapter_version", "0.1.0-g-stub")),
            "pins": pins_out,
            "impacts": [],
            "abstained_dimensions": [],
            "unsupported_dimensions": list(CORE_DIMENSIONS),
            "out_of_scope_dimensions": [],
            "no_impact": False,
            "product_gaps": gaps,
        }
    )
