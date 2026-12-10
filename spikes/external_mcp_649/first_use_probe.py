"""First-use capability probe workflow (spike #649 / ADR 0018).

Breaks the create↔runtime_verified cycle:

* Production create handoff still requires ``runtime_verified`` create evidence.
* Obtaining that stamp uses a distinct ``capability_probe`` authorization that
  does **not** require prior ``runtime_verified`` and does **not** require a
  Kernector-native tracker connection.

Simulated bundles never stamp ``runtime_verified``. Bare client claims never
stamp ``runtime_verified``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Literal, Mapping

from spikes.external_mcp_649.inventory import mark_probe_failure, mark_runtime_verified
from spikes.external_mcp_649.models import (
    WRITE_OPERATIONS,
    CapabilityEvidence,
    TrustDecision,
)

ProbeEvidenceKind = Literal[
    "untrusted_client_claim",
    "observed_mcp_transcript",
    "operator_attested",
]


@dataclass(frozen=True, slots=True)
class ProbeStepObservation:
    """One sanitized MCP tool call observed during a probe."""

    tool_name: str
    sanitized_arguments: Mapping[str, Any]
    sanitized_result: Mapping[str, Any] | None
    ok: bool
    error_class: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "sanitized_arguments",
            MappingProxyType(dict(self.sanitized_arguments)),
        )
        if self.sanitized_result is not None:
            object.__setattr__(
                self,
                "sanitized_result",
                MappingProxyType(dict(self.sanitized_result)),
            )


@dataclass(frozen=True, slots=True)
class ProbeObservationBundle:
    """Client-mediated probe package evaluated by Kernector (no tracker creds)."""

    probe_id: str
    tool_key: str
    operation: str
    workspace_id: str
    project_ref: str
    destination: str
    client_identity: str
    approved_by_user_id: str
    isolation_confirmed: bool
    steps: tuple[ProbeStepObservation, ...]
    evidence_kind: ProbeEvidenceKind
    claimed_identifier: str | None = None
    simulated: bool = False
    operator_attestation_note: str | None = None


@dataclass(frozen=True, slots=True)
class ProbeEvaluation:
    accepted: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)
    updated_evidence: CapabilityEvidence | None = None


def authorize_capability_probe(
    *,
    operation: str,
    evidence: CapabilityEvidence | None,
    isolation_confirmed: bool,
    human_approved: bool,
    project_ref: str | None,
    injection_like_metadata: bool = False,
) -> TrustDecision:
    """Authorize a first-use / revalidation probe (not a production create).

    Requires explicit write mapping and at least schema_supported inventory
    evidence. Deliberately does **not** require prior ``runtime_verified``.
    """
    reasons: list[str] = []
    if injection_like_metadata:
        return TrustDecision(
            draft_ok=False,
            handoff_ok=False,
            reasons=("metadata_looks_like_prompt_injection",),
        )
    if not human_approved:
        reasons.append("probe_requires_human_approval")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))
    if not isolation_confirmed:
        reasons.append("probe_requires_isolated_test_project")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))
    if not project_ref:
        reasons.append("probe_requires_project_ref")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))
    if evidence is None:
        reasons.append("probe_capability_unknown")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))
    if evidence.operation != operation:
        reasons.append("probe_evidence_wrong_operation")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))
    if evidence.verification_status in {
        "unsupported",
        "unmapped",
        "unknown",
        "unavailable",
    }:
        reasons.append(f"probe_blocked_{evidence.verification_status}")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))
    if evidence.mapping_kind == "unmapped" or not evidence.tool_identity:
        reasons.append("probe_requires_mapped_tool")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))
    if operation in WRITE_OPERATIONS and evidence.mapping_kind != "explicit":
        reasons.append("write_probe_requires_explicit_mapped_tool")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))
    # Probe entry states: schema inventory, revalidation, or retry after probe fail.
    # Deliberately excludes unsupported/unmapped (handled above) and does not
    # require prior runtime_verified.
    if evidence.verification_status not in {
        "schema_supported",
        "untested",
        "stale",
        "auth_failed",
        "rate_limited",
        "runtime_blocked",
        "runtime_verified",
    }:
        reasons.append(f"probe_blocked_{evidence.verification_status}")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))
    if (
        operation in WRITE_OPERATIONS
        and evidence.verification_status == "untested"
        and evidence.evidence_tier == "declared"
        and evidence.mapping_kind != "explicit"
    ):
        reasons.append("declared_auto_insufficient_for_write_probe")
        return TrustDecision(draft_ok=True, handoff_ok=False, reasons=tuple(reasons))

    reasons.append("capability_probe_authorized")
    return TrustDecision(draft_ok=True, handoff_ok=True, reasons=tuple(reasons))


def _write_has_follow_up_read(bundle: ProbeObservationBundle, create_tool: str) -> bool:
    saw_create = False
    for step in bundle.steps:
        if step.tool_name == create_tool and step.ok:
            saw_create = True
            continue
        if saw_create and step.ok and step.sanitized_result is not None:
            # Any successful post-create read/search observation counts as
            # client-mediated observation (still not a Kernector-native call).
            blob = str(step.sanitized_result).lower()
            if bundle.claimed_identifier and bundle.claimed_identifier.lower() in blob:
                return True
            if "key" in step.sanitized_result or "id" in step.sanitized_result:
                return True
    return False


def evaluate_probe_bundle(
    bundle: ProbeObservationBundle,
    *,
    baseline: CapabilityEvidence,
) -> ProbeEvaluation:
    """Accept or reject a probe bundle; may stamp ``runtime_verified``.

    Kernector does not hold tracker credentials. Trustworthy capability evidence
    without native read-back requires an approved probe plus either:

    * ``observed_mcp_transcript`` (schema-validated multi-step observations), or
    * ``operator_attested`` confirmation after the human inspects the tracker UI.

    Limitations: without transcript or attestation, the capability stays
    unverified. Individual execution ``created`` outcomes remain a separate layer.
    """
    reasons: list[str] = []
    if bundle.simulated:
        reasons.append("simulated_probe_cannot_stamp_runtime_verified")
        return ProbeEvaluation(accepted=False, reasons=tuple(reasons))
    if baseline.operation != bundle.operation:
        reasons.append("probe_baseline_wrong_operation")
        return ProbeEvaluation(accepted=False, reasons=tuple(reasons))
    if not bundle.isolation_confirmed:
        reasons.append("probe_isolation_not_confirmed")
        return ProbeEvaluation(accepted=False, reasons=tuple(reasons))
    if bundle.evidence_kind == "untrusted_client_claim":
        reasons.append("untrusted_client_claim_insufficient")
        return ProbeEvaluation(accepted=False, reasons=tuple(reasons))
    if baseline.tool_identity is None:
        reasons.append("baseline_missing_tool_identity")
        return ProbeEvaluation(accepted=False, reasons=tuple(reasons))

    failed = next((step for step in bundle.steps if not step.ok), None)
    if failed is not None:
        status = failed.error_class or "runtime_blocked"
        if status not in {
            "auth_failed",
            "rate_limited",
            "runtime_blocked",
            "unavailable",
            "stale",
        }:
            status = "runtime_blocked"
        updated = mark_probe_failure(
            baseline,
            status=status,  # type: ignore[arg-type]
            reason=f"probe_step_failed:{failed.tool_name}",
        )
        reasons.append(f"probe_step_failed:{failed.tool_name}:{status}")
        return ProbeEvaluation(
            accepted=False, reasons=tuple(reasons), updated_evidence=updated
        )

    if not bundle.steps:
        reasons.append("probe_missing_steps")
        return ProbeEvaluation(accepted=False, reasons=tuple(reasons))

    primary = next(
        (
            step
            for step in bundle.steps
            if step.tool_name == baseline.tool_identity and step.ok
        ),
        None,
    )
    if primary is None:
        reasons.append("probe_missing_primary_tool_observation")
        return ProbeEvaluation(accepted=False, reasons=tuple(reasons))

    if bundle.operation in WRITE_OPERATIONS:
        if bundle.evidence_kind == "observed_mcp_transcript":
            if not _write_has_follow_up_read(bundle, baseline.tool_identity):
                reasons.append("write_probe_requires_follow_up_read_or_attestation")
                return ProbeEvaluation(accepted=False, reasons=tuple(reasons))
        elif bundle.evidence_kind == "operator_attested":
            if not bundle.claimed_identifier or not bundle.operator_attestation_note:
                reasons.append("operator_attestation_incomplete")
                return ProbeEvaluation(accepted=False, reasons=tuple(reasons))
        else:
            reasons.append("write_probe_evidence_kind_unsupported")
            return ProbeEvaluation(accepted=False, reasons=tuple(reasons))
    else:
        if bundle.evidence_kind not in {
            "observed_mcp_transcript",
            "operator_attested",
        }:
            reasons.append("read_probe_evidence_kind_unsupported")
            return ProbeEvaluation(accepted=False, reasons=tuple(reasons))

    stamped = mark_runtime_verified(
        baseline,
        detail=f"first_use_probe:{bundle.evidence_kind}:{bundle.probe_id}",
        workspace_id=bundle.workspace_id,
        project_ref=bundle.project_ref,
        destination=bundle.destination,
    )
    # Provenance remains live_probe in CapabilityEvidence; detail records kind.
    reasons.append("runtime_verified_stamped")
    return ProbeEvaluation(
        accepted=True, reasons=tuple(reasons), updated_evidence=stamped
    )


def reject_false_runtime_claim(
    *,
    claimed_status: str,
    evidence: CapabilityEvidence,
    via_probe: bool,
) -> ProbeEvaluation:
    """Reject clients that assert runtime_verified without an accepted probe."""
    if claimed_status != "runtime_verified":
        return ProbeEvaluation(accepted=True, reasons=("no_false_runtime_claim",))
    if via_probe and evidence.verification_status == "runtime_verified":
        return ProbeEvaluation(accepted=True, reasons=("runtime_claim_matches_probe",))
    return ProbeEvaluation(
        accepted=False,
        reasons=("false_runtime_verified_claim",),
        updated_evidence=evidence,
    )
