"""Trust / fallback gate for draft vs handoff decisions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Mapping

from spikes.external_mcp_649.models import (
    WRITE_OPERATIONS,
    CapabilityEvidence,
    MetadataProvenance,
    TrustDecision,
)

_AUTHORITATIVE_META: frozenset[MetadataProvenance] = frozenset({"native_discovery"})
_UNTRUSTED_AS_CONFIG: frozenset[MetadataProvenance] = frozenset(
    {"project_evidence_recommendation"}
)


def evaluate_trust(
    *,
    metadata_provenance: MetadataProvenance,
    metadata_complete: bool,
    create_evidence: CapabilityEvidence | None,
    conflicting_sources: bool = False,
    injection_like_metadata: bool = False,
) -> TrustDecision:
    """Decide whether drafting and handoff are allowed.

    Historical/project-evidence recommendations never authorize handoff.
    Missing or failed discovery never becomes empty authoritative config.
    Write ops require explicit mapping and schema_supported or better (not Declared-only).
    """
    reasons: list[str] = []
    draft_ok = True

    if injection_like_metadata:
        reasons.append("metadata_looks_like_prompt_injection")
        return TrustDecision(draft_ok=False, handoff_ok=False, reasons=tuple(reasons))

    if conflicting_sources:
        reasons.append("metadata_source_conflict")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))

    if metadata_provenance in _UNTRUSTED_AS_CONFIG:
        reasons.append("recommendations_are_not_authoritative_config")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))

    if not metadata_complete:
        reasons.append("metadata_incomplete")
        # Draft allowed; handoff blocked when create needs meta.
        handoff_blocked_incomplete = True
    else:
        handoff_blocked_incomplete = False

    if create_evidence is None:
        reasons.append("create_capability_unknown")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))

    status = create_evidence.verification_status
    if status in {
        "unsupported",
        "unmapped",
        "unknown",
        "untested",
        "auth_failed",
        "rate_limited",
        "runtime_blocked",
        "unavailable",
        "stale",
    }:
        reasons.append(f"create_capability_{status}")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))

    if create_evidence.operation in WRITE_OPERATIONS:
        if create_evidence.mapping_kind != "explicit":
            reasons.append("write_requires_explicit_mapping")
            return TrustDecision(
                draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons)
            )
        if create_evidence.evidence_tier == "declared":
            reasons.append("declared_only_insufficient_for_write")
            return TrustDecision(
                draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons)
            )

    if handoff_blocked_incomplete:
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))

    # Prefer native_discovery for authoritative handoff; client_supplied alone is
    # allowed only when create is schema_supported+ with explicit mapping and complete.
    if metadata_provenance == "client_supplied":
        reasons.append("client_supplied_metadata_is_claim_only")
        if status not in {"schema_supported", "runtime_verified"}:
            return TrustDecision(
                draft_ok=True, handoff_ok=False, reasons=tuple(reasons)
            )

    if metadata_provenance in _AUTHORITATIVE_META or (
        metadata_provenance == "client_supplied"
        and status in {"schema_supported", "runtime_verified"}
    ):
        return TrustDecision(draft_ok=True, handoff_ok=True, reasons=tuple(reasons))

    reasons.append(f"metadata_provenance_{metadata_provenance}_not_handoff_ready")
    return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))


def metadata_is_fresh(
    fetched_at: datetime,
    *,
    now: datetime | None = None,
    ttl_seconds: int = 3600,
) -> bool:
    """Simple freshness check; exact TTL remains RQ-2."""
    current = now or datetime.now(timezone.utc)
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return (current - fetched_at).total_seconds() <= ttl_seconds


def merge_conflict(
    native: Mapping[str, object] | None,
    client: Mapping[str, object] | None,
) -> tuple[bool, tuple[str, ...]]:
    """Detect conflicting allowed-value claims; never silently merge."""
    if not native or not client:
        return False, ()
    conflicts: list[str] = []
    for key in set(native) & set(client):
        if native[key] != client[key]:
            conflicts.append(key)
    return bool(conflicts), tuple(sorted(conflicts))
