"""Classify MCP tools/list inventories into CapabilityEvidence rows."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping

from spikes.external_mcp_649.mapper import auto_map_candidates, resolve_mapping
from spikes.external_mcp_649.models import (
    KNOWN_OPERATIONS,
    WRITE_OPERATIONS,
    CapabilityEvidence,
    Completeness,
    EvidenceTier,
    Provenance,
    VerificationStatus,
)
from spikes.external_mcp_649.sanitizer import sanitize_tools_list


def schema_fingerprint(tools: list[dict[str, Any]] | tuple[dict[str, Any], ...]) -> str:
    """Stable fingerprint of a sanitized tools/list for change detection."""
    sanitized = sanitize_tools_list(list(tools))
    payload = json.dumps(sanitized, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _status_for_mapping(
    *,
    operation: str,
    tool_identity: str | None,
    mapping_kind: str,
    declared_unsupported: Mapping[str, str] | None,
) -> tuple[VerificationStatus, EvidenceTier, Provenance, Completeness, str | None]:
    if declared_unsupported and operation in declared_unsupported:
        return (
            "unsupported",
            "declared",
            "published_schema",
            "none",
            declared_unsupported[operation],
        )
    if tool_identity is None or mapping_kind == "unmapped":
        return "unmapped", "declared", "mcp_tools_list", "unknown", "no_mapping"
    if operation in WRITE_OPERATIONS and mapping_kind != "explicit":
        return (
            "unmapped",
            "declared",
            "auto_mapping",
            "unknown",
            "write_requires_explicit_mapping",
        )
    if mapping_kind == "explicit":
        return "schema_supported", "schema_supported", "explicit_mapping", "partial", None
    return "schema_supported", "schema_supported", "auto_mapping", "partial", None


def classify_inventory(
    *,
    discovered_tools: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    explicit_mappings: Mapping[str, str],
    declared_unsupported: Mapping[str, str] | None = None,
    server_version: str | None = None,
    client_version: str | None = None,
    runtime_overrides: Mapping[str, CapabilityEvidence] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str], tuple[CapabilityEvidence, ...], str]:
    """Sanitize, auto-map, and emit evidence for every known operation."""
    sanitized = sanitize_tools_list(list(discovered_tools))
    automatic = auto_map_candidates(tuple(sanitized))
    fingerprint = schema_fingerprint(sanitized)
    rows: list[CapabilityEvidence] = []
    for operation in KNOWN_OPERATIONS:
        if runtime_overrides and operation in runtime_overrides:
            rows.append(runtime_overrides[operation])
            continue
        tool_identity, mapping_kind = resolve_mapping(
            operation=operation,
            explicit=explicit_mappings,
            automatic=automatic,
        )
        status, tier, provenance, completeness, failure = _status_for_mapping(
            operation=operation,
            tool_identity=tool_identity,
            mapping_kind=mapping_kind,
            declared_unsupported=declared_unsupported,
        )
        rows.append(
            CapabilityEvidence(
                operation=operation,
                tool_identity=tool_identity if status not in {"unsupported"} else None,
                schema_evidence=f"tools/list:{tool_identity}" if tool_identity else None,
                evidence_tier=tier,
                verification_status=status,
                provenance=provenance,
                completeness=completeness,
                mapping_kind=mapping_kind,  # type: ignore[arg-type]
                verified_at=None,
                client_version=client_version,
                server_version=server_version,
                failure_reason=failure,
                runtime_verification=None,
            )
        )
    return sanitized, automatic, tuple(rows), fingerprint


def mark_runtime_verified(
    evidence: CapabilityEvidence,
    *,
    at: datetime | None = None,
    detail: str = "live_probe_ok",
) -> CapabilityEvidence:
    """Upgrade a row to runtime_verified (live probe success)."""
    when = at or datetime.now(timezone.utc)
    return CapabilityEvidence(
        operation=evidence.operation,
        tool_identity=evidence.tool_identity,
        schema_evidence=evidence.schema_evidence,
        evidence_tier="runtime_verified",
        verification_status="runtime_verified",
        provenance="live_probe",
        completeness=evidence.completeness if evidence.completeness != "none" else "partial",
        mapping_kind=evidence.mapping_kind,
        verified_at=when,
        client_version=evidence.client_version,
        server_version=evidence.server_version,
        failure_reason=None,
        runtime_verification=detail,
    )


def mark_probe_failure(
    evidence: CapabilityEvidence,
    *,
    status: VerificationStatus,
    reason: str,
) -> CapabilityEvidence:
    """Record a failed live probe without inventing support."""
    return CapabilityEvidence(
        operation=evidence.operation,
        tool_identity=evidence.tool_identity,
        schema_evidence=evidence.schema_evidence,
        evidence_tier=evidence.evidence_tier,
        verification_status=status,
        provenance="live_probe",
        completeness=evidence.completeness,
        mapping_kind=evidence.mapping_kind,
        verified_at=None,
        client_version=evidence.client_version,
        server_version=evidence.server_version,
        failure_reason=reason,
        runtime_verification=f"failed:{status}",
    )


def downgrade_stale(
    evidence: CapabilityEvidence,
    *,
    reason: str = "schema_fingerprint_changed",
    force: bool = False,
) -> CapabilityEvidence:
    """Prior runtime_verified becomes stale after schema change.

    When ``force`` is True (fingerprint changed and this op was previously
    runtime-verified), mark the refreshed row stale even if it re-classified
    as schema_supported.
    """
    if not force and evidence.verification_status != "runtime_verified":
        return evidence
    return CapabilityEvidence(
        operation=evidence.operation,
        tool_identity=evidence.tool_identity,
        schema_evidence=evidence.schema_evidence,
        evidence_tier="schema_supported",
        verification_status="stale",
        provenance=evidence.provenance,
        completeness=evidence.completeness,
        mapping_kind=evidence.mapping_kind,
        verified_at=None,
        client_version=evidence.client_version,
        server_version=evidence.server_version,
        failure_reason=reason,
        runtime_verification=evidence.runtime_verification,
    )
