"""API contract change detection ports and types (ADR 0021)."""

from domain.contract_change.models import (
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    ContractDocumentInput,
    ContractDocumentProvenance,
    NormalizationFailure,
    NormalizationFailureCode,
    NormalizationFidelity,
    NormalizationSuccess,
    NormalizedContractSpec,
    ReferencedContractDocument,
    UnknownReasonCode,
    evidence_from_normalization_failure,
    fingerprint_contract_document,
    rollup_evidence,
)
from domain.contract_change.ports import ContractChangeSource, SpecificationNormalizer

__all__ = [
    "ChangeStatus",
    "CompatibilityClassification",
    "Completeness",
    "ContractChangeEvidence",
    "ContractChangeItem",
    "ContractChangeSource",
    "ContractDocumentInput",
    "ContractDocumentProvenance",
    "NormalizationFailure",
    "NormalizationFailureCode",
    "NormalizationFidelity",
    "NormalizationSuccess",
    "NormalizedContractSpec",
    "ReferencedContractDocument",
    "SpecificationNormalizer",
    "UnknownReasonCode",
    "evidence_from_normalization_failure",
    "fingerprint_contract_document",
    "rollup_evidence",
]
