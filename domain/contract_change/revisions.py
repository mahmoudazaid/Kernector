"""Contract revision records and explicit pair selection (ADR 0021 / #737)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from domain.contract_change.models import (
    ContractChangeEvidence,
    ContractDocumentProvenance,
    EvidenceAvailability,
    ReferencedContractDocument,
    _optional_non_empty,
    _require_bytes,
    _require_non_empty_str,
    fingerprint_contract_document,
)
from domain.errors import DomainValidationError


def _require_aware(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime):
        raise DomainValidationError(f"{name} must be a datetime")
    if value.tzinfo is None:
        raise DomainValidationError(f"{name} must be timezone-aware")
    return value


def _require_referenced_documents(
    value: object,
) -> tuple[ReferencedContractDocument, ...]:
    if not isinstance(value, tuple):
        raise DomainValidationError("referenced_documents must be a tuple")
    seen_paths: set[str] = set()
    for ref in value:
        if not isinstance(ref, ReferencedContractDocument):
            raise DomainValidationError(
                "referenced_documents must contain ReferencedContractDocument"
            )
        if ref.relative_path in seen_paths:
            raise DomainValidationError("duplicate referenced_documents path")
        seen_paths.add(ref.relative_path)
    return value


@dataclass(frozen=True, slots=True)
class ContractRevisionDraft:
    """Caller input for idempotent revision ingest. The store assigns identity."""

    project_id: str
    contract_id: str
    original_bytes: bytes
    provenance: ContractDocumentProvenance
    referenced_documents: tuple[ReferencedContractDocument, ...] = ()
    normalized_bytes: bytes | None = None
    normalized_fingerprint: str | None = None
    normalizer_version: str | None = None

    def __post_init__(self) -> None:
        _require_non_empty_str(self.project_id, "project_id")
        _require_non_empty_str(self.contract_id, "contract_id")
        object.__setattr__(
            self, "original_bytes", _require_bytes(self.original_bytes, "original_bytes")
        )
        if not isinstance(self.provenance, ContractDocumentProvenance):
            raise DomainValidationError("provenance must be a ContractDocumentProvenance")
        object.__setattr__(
            self,
            "referenced_documents",
            _require_referenced_documents(self.referenced_documents),
        )
        if (self.normalized_bytes is None) != (self.normalized_fingerprint is None):
            raise DomainValidationError(
                "normalized_bytes and normalized_fingerprint must both be set or both be None"
            )
        if self.normalized_bytes is not None:
            object.__setattr__(
                self,
                "normalized_bytes",
                _require_bytes(self.normalized_bytes, "normalized_bytes"),
            )
            _require_non_empty_str(self.normalized_fingerprint, "normalized_fingerprint")
            version = self.normalizer_version or "normalizer.v1"
            _require_non_empty_str(version, "normalizer_version")
            object.__setattr__(self, "normalizer_version", version)
        elif self.normalizer_version is not None:
            raise DomainValidationError(
                "normalizer_version requires normalized_bytes and normalized_fingerprint"
            )

    @property
    def content_fingerprint(self) -> str:
        """Fingerprint of original bytes plus companions (idempotency key component)."""
        return fingerprint_contract_document(
            self.original_bytes, self.referenced_documents
        )


@dataclass(frozen=True, slots=True)
class ContractRevision:
    """One stored contract revision inside a workspace."""

    revision_id: str
    workspace_id: str
    project_id: str
    contract_id: str
    content_fingerprint: str
    original_bytes: bytes
    provenance: ContractDocumentProvenance
    created_at: datetime
    referenced_documents: tuple[ReferencedContractDocument, ...] = ()
    normalized_bytes: bytes | None = None
    normalized_fingerprint: str | None = None

    def __post_init__(self) -> None:
        _require_non_empty_str(self.revision_id, "revision_id")
        _require_non_empty_str(self.workspace_id, "workspace_id")
        _require_non_empty_str(self.project_id, "project_id")
        _require_non_empty_str(self.contract_id, "contract_id")
        object.__setattr__(
            self, "original_bytes", _require_bytes(self.original_bytes, "original_bytes")
        )
        if not isinstance(self.provenance, ContractDocumentProvenance):
            raise DomainValidationError("provenance must be a ContractDocumentProvenance")
        object.__setattr__(
            self,
            "referenced_documents",
            _require_referenced_documents(self.referenced_documents),
        )
        _require_aware(self.created_at, "created_at")
        expected = fingerprint_contract_document(
            self.original_bytes, self.referenced_documents
        )
        if self.content_fingerprint != expected:
            raise DomainValidationError(
                "content_fingerprint must match fingerprint_contract_document"
            )
        if (self.normalized_bytes is None) != (self.normalized_fingerprint is None):
            raise DomainValidationError(
                "normalized_bytes and normalized_fingerprint must both be set or both be None"
            )
        if self.normalized_bytes is not None:
            object.__setattr__(
                self,
                "normalized_bytes",
                _require_bytes(self.normalized_bytes, "normalized_bytes"),
            )
            _require_non_empty_str(self.normalized_fingerprint, "normalized_fingerprint")


@dataclass(frozen=True, slots=True)
class ComparisonPairSelection:
    """Explicit baseline (current) → candidate (proposed) pair. No newest fallback."""

    baseline_revision_id: str
    candidate_revision_id: str
    project_id: str
    contract_id: str

    def __post_init__(self) -> None:
        _require_non_empty_str(self.baseline_revision_id, "baseline_revision_id")
        _require_non_empty_str(self.candidate_revision_id, "candidate_revision_id")
        _require_non_empty_str(self.project_id, "project_id")
        _require_non_empty_str(self.contract_id, "contract_id")
        if self.baseline_revision_id == self.candidate_revision_id:
            raise DomainValidationError(
                "baseline_revision_id and candidate_revision_id must differ"
            )


@dataclass(frozen=True, slots=True)
class ComparisonProfileMetadata:
    """Immutable comparison profile recorded beside durable evidence."""

    comparison_profile_id: str
    engine_name: str
    engine_version: str
    image_digest: str
    mapper_version: str
    normalizer_version: str
    coverage_matrix_id: str

    def __post_init__(self) -> None:
        for name in (
            "comparison_profile_id",
            "engine_name",
            "engine_version",
            "image_digest",
            "mapper_version",
            "normalizer_version",
            "coverage_matrix_id",
        ):
            _require_non_empty_str(getattr(self, name), name)


@dataclass(frozen=True, slots=True)
class StoredChangeEvidence:
    """Durable evidence plus the idempotency identity it was stored under."""

    workspace_id: str
    project_id: str
    contract_id: str
    baseline_revision_id: str
    candidate_revision_id: str
    comparison_profile_id: str
    schema_version: int
    evidence: ContractChangeEvidence

    def __post_init__(self) -> None:
        _require_non_empty_str(self.workspace_id, "workspace_id")
        _require_non_empty_str(self.project_id, "project_id")
        _require_non_empty_str(self.contract_id, "contract_id")
        _require_non_empty_str(self.baseline_revision_id, "baseline_revision_id")
        _require_non_empty_str(self.candidate_revision_id, "candidate_revision_id")
        _require_non_empty_str(self.comparison_profile_id, "comparison_profile_id")
        if self.schema_version not in (1, 2):
            raise DomainValidationError("schema_version must be 1 or 2")
        if not isinstance(self.evidence, ContractChangeEvidence):
            raise DomainValidationError("evidence must be ContractChangeEvidence")
        if (
            self.schema_version == 2
            and self.evidence.engine_name is None
            and self.evidence.detector != "orchestration"
        ):
            raise DomainValidationError(
                "schema_version 2 engine evidence requires engine_name and engine_version"
            )


@dataclass(frozen=True, slots=True)
class EvidenceReadResult:
    """Provider-independent read result. Missing profiles are unavailable."""

    availability: EvidenceAvailability
    evidence: ContractChangeEvidence | None = None
    comparison_profile_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.availability, EvidenceAvailability):
            raise DomainValidationError("availability must be an EvidenceAvailability")
        if self.comparison_profile_id is not None:
            object.__setattr__(
                self,
                "comparison_profile_id",
                _optional_non_empty(self.comparison_profile_id, "comparison_profile_id"),
            )
        if self.availability is EvidenceAvailability.UNAVAILABLE:
            if self.evidence is not None:
                raise DomainValidationError("unavailable results must not carry evidence")
            return
        if not isinstance(self.evidence, ContractChangeEvidence):
            raise DomainValidationError("available and unknown results require evidence")


def availability_for_evidence(evidence: ContractChangeEvidence) -> EvidenceAvailability:
    """Map stored evidence to a reader outcome. Incomplete is never available."""
    from domain.contract_change.models import (
        CompatibilityClassification,
        Completeness,
    )

    if (
        evidence.completeness is Completeness.COMPLETE
        and evidence.classification
        in (
            CompatibilityClassification.BREAKING,
            CompatibilityClassification.NON_BREAKING,
        )
    ):
        return EvidenceAvailability.AVAILABLE
    return EvidenceAvailability.UNKNOWN
