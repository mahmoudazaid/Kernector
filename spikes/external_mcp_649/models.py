"""Provider-/client-agnostic capability and handoff models for spike #649."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any, Final, Literal, Mapping

EvidenceTier = Literal["declared", "schema_supported", "runtime_verified"]
VerificationStatus = Literal[
    "runtime_verified",
    "schema_supported",
    "unsupported",
    "unavailable",
    "untested",
    "auth_failed",
    "rate_limited",
    "runtime_blocked",
    "stale",
    "unmapped",
    "unknown",
]
Provenance = Literal[
    "mcp_tools_list",
    "published_schema",
    "explicit_mapping",
    "auto_mapping",
    "live_probe",
    "kernector_native_410",
    "user_supplied",
    "project_evidence_recommendation",
]
Completeness = Literal["full", "partial", "unknown", "none"]
MappingKind = Literal["explicit", "automatic", "unmapped"]
OutcomeTag = Literal[
    "handed_off",
    "client_reported",
    "created",
    "failed",
    "ambiguous",
    "rejected",
]
MetadataProvenance = Literal[
    "native_discovery",
    "client_supplied",
    "user_supplied",
    "project_evidence_recommendation",
]

BLOCKING_STATUSES: Final[frozenset[str]] = frozenset(
    {
        "unsupported",
        "unavailable",
        "untested",
        "auth_failed",
        "rate_limited",
        "runtime_blocked",
        "stale",
        "unmapped",
        "unknown",
    }
)

# Probe / revalidation outcomes preserved across same-inventory re-registration.
# Classification statuses (unmapped/unsupported/untested) are always reclassified.
PRESERVE_PROBE_STATUSES: Final[frozenset[str]] = frozenset(
    {"auth_failed", "rate_limited", "runtime_blocked", "stale"}
)

KNOWN_OPERATIONS: Final[tuple[str, ...]] = (
    "discover_metadata",
    "discover_assignable_users",
    "discover_issue_types",
    "discover_create_fields",
    "discover_priorities",
    "discover_severities",
    "discover_components",
    "discover_custom_field_allowed_values",
    "discover_link_types",
    "discover_transitions",
    "create_work_item",
    "update_work_item",
    "search_work_items",
    "report_create_result",
)

WRITE_OPERATIONS: Final[frozenset[str]] = frozenset(
    {"create_work_item", "update_work_item"}
)


@dataclass(frozen=True, slots=True)
class CapabilityEvidence:
    """One external tool × operation evidence row (ADR 0017 tiers / §4.1)."""

    operation: str
    tool_identity: str | None
    schema_evidence: str | None
    evidence_tier: EvidenceTier
    verification_status: VerificationStatus
    provenance: Provenance
    completeness: Completeness
    mapping_kind: MappingKind
    verified_at: datetime | None = None
    failed_at: datetime | None = None
    client_identity: str | None = None
    client_version: str | None = None
    server_version: str | None = None
    workspace_id: str | None = None
    project_ref: str | None = None
    destination: str | None = None
    failure_reason: str | None = None
    runtime_verification: str | None = None


@dataclass(frozen=True, slots=True)
class ExternalToolDescriptor:
    """Catalog entry for one external MCP server / tool family."""

    tool_key: str
    server_identity: str
    server_version: str | None
    protocol_version: str | None
    discovered_tools: tuple[Mapping[str, Any], ...]
    semantic_mappings: Mapping[str, str]
    auto_mapping_candidates: Mapping[str, str]
    compatibility_range: str | None
    schema_fingerprint: str
    registered_at: datetime
    revalidation_due_at: datetime | None
    client_identity: str | None = None
    client_version: str | None = None
    workspace_id: str | None = None
    project_ref: str | None = None
    evidence: tuple[CapabilityEvidence, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "semantic_mappings",
            MappingProxyType(dict(self.semantic_mappings)),
        )
        object.__setattr__(
            self,
            "auto_mapping_candidates",
            MappingProxyType(dict(self.auto_mapping_candidates)),
        )


@dataclass(frozen=True, slots=True)
class HandoffDescriptor:
    """Conceptual one-time handoff binding for client-mediated execution."""

    handoff_id: str
    workspace_id: str
    user_id: str
    project_ref: str
    approved_payload_hash: str
    metadata_snapshot_ref: str
    metadata_provenance: MetadataProvenance
    metadata_fetched_at: datetime
    capability_tool_key: str
    capability_snapshot_hash: str
    destination: str
    expires_at: datetime
    execution_mode: Literal["client_mediated", "capability_probe"] = "client_mediated"
    consumed: bool = False


@dataclass(frozen=True, slots=True)
class OutcomeRecord:
    """Spike-local create outcome aligned with intended #648/#655 semantics."""

    tag: OutcomeTag
    identifier: str | None = None
    verification_source: str | None = None
    detail: str | None = None
    handoff_id: str | None = None

    def __post_init__(self) -> None:
        if (
            self.tag == "created"
            and self.verification_source == "external_client_report"
        ):
            raise ValueError("external_client_report_insufficient_for_created")

    @property
    def is_verified_success(self) -> bool:
        if self.tag != "created" or not self.identifier or not self.verification_source:
            return False
        if self.verification_source == "external_client_report":
            return False
        return self.verification_source in {"provider_response", "reconciliation"}


@dataclass(frozen=True, slots=True)
class TrustDecision:
    draft_ok: bool
    handoff_ok: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)
