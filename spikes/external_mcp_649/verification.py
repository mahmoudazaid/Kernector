"""Reusable verification harness for external MCP tool onboarding."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from spikes.external_mcp_649.catalog import ExternalCapabilityCatalog
from spikes.external_mcp_649.models import KNOWN_OPERATIONS, WRITE_OPERATIONS
from spikes.external_mcp_649.sanitizer import find_unsanitized_secrets, sanitize_tools_list


@dataclass(frozen=True, slots=True)
class HarnessResult:
    ok: bool
    failures: tuple[str, ...]


def run_verification_harness(
    catalog: ExternalCapabilityCatalog,
    tool_key: str,
    *,
    previous_fingerprint: str | None = None,
) -> HarnessResult:
    """Contract checks every onboarded external tool must pass."""
    failures: list[str] = []
    descriptor = catalog.get(tool_key)
    if descriptor is None:
        return HarnessResult(ok=False, failures=("tool_not_registered",))

    for index, tool in enumerate(descriptor.discovered_tools):
        leaks = find_unsanitized_secrets(tool, path=f"tools[{index}]")
        if leaks:
            failures.append(f"secret_leak_in_inventory:{leaks[0]}")
            break

    ops = {row.operation for row in descriptor.evidence}
    missing = [op for op in KNOWN_OPERATIONS if op not in ops]
    if missing:
        failures.append(f"missing_operations:{','.join(missing)}")

    for row in descriptor.evidence:
        if (
            row.verification_status == "runtime_verified"
            and row.tool_identity is None
        ):
            failures.append(f"runtime_without_tool:{row.operation}")
        if row.operation in WRITE_OPERATIONS:
            if (
                row.mapping_kind != "explicit"
                and row.verification_status == "runtime_verified"
            ):
                failures.append(f"write_runtime_without_explicit:{row.operation}")
            if (
                row.evidence_tier == "declared"
                and row.verification_status
                in {"schema_supported", "runtime_verified"}
            ):
                failures.append(f"declared_inflated:{row.operation}")
        if (
            row.mapping_kind == "automatic"
            and row.verification_status == "schema_supported"
        ):
            failures.append(f"auto_inflated_to_schema_supported:{row.operation}")
        if (
            row.verification_status == "schema_supported"
            and row.tool_identity is None
        ):
            failures.append(f"schema_supported_without_tool:{row.operation}")

    if previous_fingerprint and previous_fingerprint != descriptor.schema_fingerprint:
        for row in descriptor.evidence:
            if row.verification_status == "runtime_verified":
                failures.append(f"stale_runtime_not_downgraded:{row.operation}")

    return HarnessResult(ok=not failures, failures=tuple(failures))


def assert_second_tool_onboarding(
    catalog: ExternalCapabilityCatalog,
    first_key: str,
    second_key: str,
) -> HarnessResult:
    """Both tools pass harness; framework keys coexist without collision."""
    failures: list[str] = []
    if first_key == second_key:
        failures.append("tool_keys_must_differ")
    for key in (first_key, second_key):
        result = run_verification_harness(catalog, key)
        if not result.ok:
            failures.extend(f"{key}:{f}" for f in result.failures)
    keys = catalog.list_keys()
    if first_key not in keys or second_key not in keys:
        failures.append("catalog_missing_tool")
    return HarnessResult(ok=not failures, failures=tuple(failures))


def load_tools_list_fixture(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sanitize fixture tools/list before catalog registration."""
    return sanitize_tools_list(raw)
