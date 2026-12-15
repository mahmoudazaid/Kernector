"""Classify MCP tools/list inventories into CapabilityEvidence rows."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping

from spikes.external_mcp_649.mapper import (
    auto_map_candidates,
    discovered_tool_names,
    resolve_mapping,
)
from spikes.external_mcp_649.models import (
    KNOWN_OPERATIONS,
    PRESERVE_PROBE_STATUSES,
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
    declared_untested: Mapping[str, str] | None,
) -> tuple[VerificationStatus, EvidenceTier, Provenance, Completeness, str | None]:
    if declared_unsupported and operation in declared_unsupported:
        return (
            "unsupported",
            "declared",
            "published_schema",
            "none",
            declared_unsupported[operation],
        )
    if declared_untested and operation in declared_untested:
        return (
            "untested",
            "declared",
            "mcp_tools_list",
            "unknown",
            declared_untested[operation],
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
    return "untested", "declared", "auto_mapping", "unknown", "auto_candidate_only"


def classify_inventory(
    *,
    discovered_tools: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    explicit_mappings: Mapping[str, str],
    declared_unsupported: Mapping[str, str] | None = None,
    declared_untested: Mapping[str, str] | None = None,
    server_version: str | None = None,
    client_identity: str | None = None,
    client_version: str | None = None,
    workspace_id: str | None = None,
    project_ref: str | None = None,
    destination: str | None = None,
    runtime_overrides: Mapping[str, CapabilityEvidence] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str], tuple[CapabilityEvidence, ...], str]:
    """Sanitize, auto-map, and emit evidence for every known operation."""
    sanitized = sanitize_tools_list(list(discovered_tools))
    names = discovered_tool_names(tuple(sanitized))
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
            discovered_names=names,
        )
        status, tier, provenance, completeness, failure = _status_for_mapping(
            operation=operation,
            tool_identity=tool_identity,
            mapping_kind=mapping_kind,
            declared_unsupported=declared_unsupported,
            declared_untested=declared_untested,
        )
        rows.append(
            CapabilityEvidence(
                operation=operation,
                tool_identity=tool_identity if status != "unsupported" else None,
                schema_evidence=(
                    f"tools/list:{tool_identity}" if tool_identity else None
                ),
                evidence_tier=tier,
                verification_status=status,
                provenance=provenance,
                completeness=completeness,
                mapping_kind=mapping_kind,  # type: ignore[arg-type]
                verified_at=None,
                failed_at=None,
                client_identity=client_identity,
                client_version=client_version,
                server_version=server_version,
                workspace_id=workspace_id,
                project_ref=project_ref,
                destination=destination,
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
    workspace_id: str | None = None,
    project_ref: str | None = None,
    destination: str | None = None,
) -> CapabilityEvidence:
    """Upgrade a mapped row to runtime_verified after a successful live probe."""
    if evidence.tool_identity is None or evidence.mapping_kind == "unmapped":
        raise ValueError("runtime_verified_requires_mapped_tool")
    if evidence.verification_status == "unsupported":
        raise ValueError("runtime_verified_rejects_unsupported")
    if evidence.operation in WRITE_OPERATIONS and evidence.mapping_kind != "explicit":
        raise ValueError("write_runtime_requires_explicit_mapping")
    when = at or datetime.now(timezone.utc)
    return CapabilityEvidence(
        operation=evidence.operation,
        tool_identity=evidence.tool_identity,
        schema_evidence=evidence.schema_evidence,
        evidence_tier="runtime_verified",
        verification_status="runtime_verified",
        provenance="live_probe",
        completeness=(
            evidence.completeness if evidence.completeness != "none" else "partial"
        ),
        mapping_kind=evidence.mapping_kind,
        verified_at=when,
        failed_at=None,
        client_identity=evidence.client_identity,
        client_version=evidence.client_version,
        server_version=evidence.server_version,
        workspace_id=workspace_id if workspace_id is not None else evidence.workspace_id,
        project_ref=project_ref if project_ref is not None else evidence.project_ref,
        destination=destination if destination is not None else evidence.destination,
        failure_reason=None,
        runtime_verification=detail,
    )


def mark_probe_failure(
    evidence: CapabilityEvidence,
    *,
    status: VerificationStatus,
    reason: str,
    at: datetime | None = None,
) -> CapabilityEvidence:
    """Record a failed live probe without inventing support."""
    if status not in PRESERVE_PROBE_STATUSES and status != "unavailable":
        raise ValueError("probe_failure_requires_blocking_status")
    when = at or datetime.now(timezone.utc)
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
        failed_at=when,
        client_identity=evidence.client_identity,
        client_version=evidence.client_version,
        server_version=evidence.server_version,
        workspace_id=evidence.workspace_id,
        project_ref=evidence.project_ref,
        destination=evidence.destination,
        failure_reason=reason,
        runtime_verification=f"failed:{status}",
    )


def mark_stale(
    evidence: CapabilityEvidence,
    *,
    reason: str,
    at: datetime | None = None,
) -> CapabilityEvidence:
    """Downgrade prior verification when schema/mapping/scope changes."""
    when = at or datetime.now(timezone.utc)
    return CapabilityEvidence(
        operation=evidence.operation,
        tool_identity=evidence.tool_identity,
        schema_evidence=evidence.schema_evidence,
        evidence_tier=(
            "schema_supported"
            if evidence.evidence_tier == "runtime_verified"
            else evidence.evidence_tier
        ),
        verification_status="stale",
        provenance=evidence.provenance,
        completeness=evidence.completeness,
        mapping_kind=evidence.mapping_kind,
        verified_at=None,
        failed_at=when,
        client_identity=evidence.client_identity,
        client_version=evidence.client_version,
        server_version=evidence.server_version,
        workspace_id=evidence.workspace_id,
        project_ref=evidence.project_ref,
        destination=evidence.destination,
        failure_reason=reason,
        runtime_verification=None,
    )


def downgrade_stale(
    evidence: CapabilityEvidence,
    *,
    reason: str = "schema_fingerprint_changed",
) -> CapabilityEvidence:
    """Prior runtime_verified becomes stale after inventory/version/identity change."""
    return CapabilityEvidence(
        operation=evidence.operation,
        tool_identity=evidence.tool_identity,
        schema_evidence=evidence.schema_evidence,
        evidence_tier="schema_supported" if evidence.tool_identity else "declared",
        verification_status="stale",
        provenance=evidence.provenance,
        completeness=evidence.completeness,
        mapping_kind=evidence.mapping_kind,
        verified_at=None,
        failed_at=evidence.failed_at,
        client_identity=evidence.client_identity,
        client_version=evidence.client_version,
        server_version=evidence.server_version,
        workspace_id=evidence.workspace_id,
        project_ref=evidence.project_ref,
        destination=evidence.destination,
        failure_reason=reason,
        runtime_verification=evidence.runtime_verification,
    )


def _scope_matches(old: CapabilityEvidence, new: CapabilityEvidence) -> bool:
    for attr in ("workspace_id", "project_ref", "destination"):
        old_v = getattr(old, attr)
        new_v = getattr(new, attr)
        if old_v != new_v:
            return False
    return True


def _copy_status(
    *,
    template: CapabilityEvidence,
    status_source: CapabilityEvidence,
) -> CapabilityEvidence:
    return CapabilityEvidence(
        operation=template.operation,
        tool_identity=template.tool_identity,
        schema_evidence=template.schema_evidence,
        evidence_tier=status_source.evidence_tier,
        verification_status=status_source.verification_status,
        provenance=status_source.provenance,
        completeness=status_source.completeness,
        mapping_kind=template.mapping_kind,
        verified_at=status_source.verified_at,
        failed_at=status_source.failed_at,
        client_identity=template.client_identity or status_source.client_identity,
        client_version=template.client_version or status_source.client_version,
        server_version=template.server_version or status_source.server_version,
        workspace_id=status_source.workspace_id or template.workspace_id,
        project_ref=status_source.project_ref or template.project_ref,
        destination=status_source.destination or template.destination,
        failure_reason=status_source.failure_reason,
        runtime_verification=status_source.runtime_verification,
    )


def merge_preserved_evidence(
    *,
    fresh: tuple[CapabilityEvidence, ...],
    previous: tuple[CapabilityEvidence, ...],
    fingerprint_changed: bool,
    version_changed: bool,
    server_identity_changed: bool = False,
) -> tuple[CapabilityEvidence, ...]:
    """Merge prior probe/runtime evidence into a fresh classification.

    - ``unsupported`` / ``unmapped`` / ``untested`` always come from the new
      inventory (so discover→map and declared_unsupported can win).
    - Explicit ``runtime_overrides`` on the fresh row always win.
    - ``runtime_verified`` carries forward only when tool, mapping kind, and
      scope still match and inventory/version/server identity are unchanged.
    - Only probe outcomes in ``PRESERVE_PROBE_STATUSES`` are preserved otherwise.
    """
    prior = {row.operation: row for row in previous}
    out: list[CapabilityEvidence] = []
    identity_changed = fingerprint_changed or version_changed or server_identity_changed

    for row in fresh:
        old = prior.get(row.operation)
        if old is None:
            out.append(row)
            continue

        # Fresh override / new classification that must not be erased.
        if row.provenance == "live_probe" and row.verification_status in (
            PRESERVE_PROBE_STATUSES | {"runtime_verified"}
        ):
            out.append(row)
            continue
        if row.verification_status in {"unsupported", "unmapped", "untested"}:
            out.append(row)
            continue

        if identity_changed:
            if old.verification_status == "runtime_verified":
                out.append(downgrade_stale(row, reason="inventory_or_version_changed"))
            else:
                # Reclassify — do not turn unsupported/untested into stale.
                out.append(row)
            continue

        # Same fingerprint + version + server identity.
        if old.verification_status == "runtime_verified":
            if (
                old.tool_identity == row.tool_identity
                and old.mapping_kind == row.mapping_kind
                and _scope_matches(old, row)
                and row.verification_status == "schema_supported"
            ):
                out.append(_copy_status(template=row, status_source=old))
            else:
                out.append(row)
            continue

        if old.verification_status in PRESERVE_PROBE_STATUSES:
            if (
                old.tool_identity == row.tool_identity
                and old.mapping_kind == row.mapping_kind
                and _scope_matches(old, row)
            ):
                out.append(_copy_status(template=row, status_source=old))
            else:
                out.append(row)
            continue

        out.append(row)
    return tuple(out)
