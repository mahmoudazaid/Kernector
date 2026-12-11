"""Trust / fallback gate for draft vs handoff decisions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Mapping

from spikes.external_mcp_649.models import (
    CapabilityEvidence,
    MetadataProvenance,
    TrustDecision,
)

_AUTHORITATIVE_META: frozenset[MetadataProvenance] = frozenset({"native_discovery"})
_UNTRUSTED_AS_CONFIG: frozenset[MetadataProvenance] = frozenset(
    {"project_evidence_recommendation", "user_supplied"}
)


def evaluate_trust(
    *,
    metadata_provenance: MetadataProvenance,
    metadata_complete: bool,
    create_evidence: CapabilityEvidence | None,
    conflicting_sources: bool = False,
    injection_like_metadata: bool = False,
    expected_workspace_id: str | None = None,
    expected_project_ref: str | None = None,
    expected_destination: str | None = None,
    metadata_fetched_at: datetime | None = None,
    revalidation_due_at: datetime | None = None,
    now: datetime | None = None,
    metadata_ttl_seconds: int = 3600,
) -> TrustDecision:
    """Decide whether drafting and **production** create handoff are allowed.

    This gate is for production ``client_mediated`` execution only. First-use /
    revalidation probes use ``authorize_capability_probe`` and must not call
    this function (that would reintroduce the create↔runtime_verified cycle).

    Production create handoff requires ``runtime_verified`` evidence on
    ``create_work_item`` only (ADR 0017 §5 / ADR 0018). Schema-supported alone
    never authorizes production create handoff. User-supplied and
    project-evidence recommendations never authorize handoff.

    Layers (kept separate):

    1. Capability verification — catalog / first-use probe
    2. Metadata validation — provenance / freshness / conflicts (this gate)
    3. Execution authorization — production handoff (this gate) vs probe auth
    4. Outcome verification — per-execution ``OutcomeRecord`` (not this gate)
    """
    reasons: list[str] = []
    draft_ok = True
    current = now or datetime.now(timezone.utc)

    if injection_like_metadata:
        reasons.append("metadata_looks_like_prompt_injection")
        return TrustDecision(draft_ok=False, handoff_ok=False, reasons=tuple(reasons))

    if conflicting_sources:
        reasons.append("metadata_source_conflict")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))

    if metadata_provenance in _UNTRUSTED_AS_CONFIG:
        reasons.append(f"metadata_provenance_{metadata_provenance}_not_authoritative")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))

    if not metadata_complete:
        reasons.append("metadata_incomplete")
        handoff_blocked_incomplete = True
    else:
        handoff_blocked_incomplete = False

    if create_evidence is None:
        reasons.append("create_capability_unknown")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))

    if create_evidence.operation != "create_work_item":
        reasons.append("create_evidence_wrong_operation")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))

    status = create_evidence.verification_status
    if status != "runtime_verified":
        reasons.append(f"create_capability_{status}_not_runtime_verified")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))

    if create_evidence.mapping_kind != "explicit":
        reasons.append("write_requires_explicit_mapping")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))
    if create_evidence.tool_identity is None:
        reasons.append("write_requires_tool_identity")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))

    if expected_workspace_id is not None and (
        create_evidence.workspace_id != expected_workspace_id
    ):
        reasons.append("create_evidence_workspace_mismatch")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))
    if expected_project_ref is not None and (
        create_evidence.project_ref != expected_project_ref
    ):
        reasons.append("create_evidence_project_mismatch")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))
    if expected_destination is not None and (
        create_evidence.destination != expected_destination
    ):
        reasons.append("create_evidence_destination_mismatch")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))

    if revalidation_due_at is not None:
        due = revalidation_due_at
        if due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        if due <= current:
            reasons.append("capability_revalidation_due")
            return TrustDecision(
                draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons)
            )

    if metadata_fetched_at is not None and not metadata_is_fresh(
        metadata_fetched_at, now=current, ttl_seconds=metadata_ttl_seconds
    ):
        reasons.append("metadata_stale_or_future")
        return TrustDecision(draft_ok=draft_ok, handoff_ok=False, reasons=tuple(reasons))

    if handoff_blocked_incomplete:
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))

    if metadata_provenance == "client_supplied":
        reasons.append("client_supplied_metadata_is_claim_only")

    if metadata_provenance in _AUTHORITATIVE_META or metadata_provenance == (
        "client_supplied"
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
    """Freshness check: reject stale and future timestamps (RQ-2 default TTL)."""
    current = now or datetime.now(timezone.utc)
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if fetched_at > current:
        return False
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
