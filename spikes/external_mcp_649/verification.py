"""Reusable verification harness for external MCP tool onboarding."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from spikes.external_mcp_649.catalog import ExternalCapabilityCatalog
from spikes.external_mcp_649.models import KNOWN_OPERATIONS, WRITE_OPERATIONS
from spikes.external_mcp_649.sanitizer import sanitize_tools_list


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

    # 1. Schema inventory sanitized — no obvious secrets retained.
    for tool in descriptor.discovered_tools:
        blob = str(tool).lower()
        if "bearer " in blob or "sk-" in blob or "authorization': '" in blob:
            # Redacted placeholders are fine.
            if "[redacted]" not in blob:
                failures.append("secret_leak_in_inventory")
                break

    # 2. Mapping completeness — every known op has a status row.
    ops = {row.operation for row in descriptor.evidence}
    missing = [op for op in KNOWN_OPERATIONS if op not in ops]
    if missing:
        failures.append(f"missing_operations:{','.join(missing)}")

    # 3. Partial support accepted — no requirement that all ops are supported.
    # 4. Write-gate — Declared-only / unmapped create must not look runtime_verified.
    for row in descriptor.evidence:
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

    # 5. Version-change — if previous fingerprint provided and differs, expect stale
    #    or non-runtime_verified on previously verified ops is caller responsibility;
    #    here we only flag if fingerprints match incorrectly claimed.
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
    """Both tools pass harness; frameworks keys coexist without collision."""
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
