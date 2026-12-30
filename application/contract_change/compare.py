"""Compare stored revisions and persist durable evidence (#738)."""

from __future__ import annotations

from dataclasses import dataclass

from application.errors import InputRejectedError
from domain.contract_change.errors import TransientComparisonError
from domain.contract_change.models import (
    ContractChangeEvidence,
    ContractDocumentInput,
    EvidenceAvailability,
    NormalizationFailure,
    NormalizationSuccess,
    NormalizedContractSpec,
    evidence_from_normalization_failure,
)
from domain.contract_change.ports import (
    ChangeEvidenceStore,
    ContractChangeAuthorizer,
    ContractChangeSource,
    ContractRevisionStore,
    SpecificationNormalizer,
)
from domain.contract_change.revisions import (
    ComparisonProfileMetadata,
    ContractRevision,
    availability_for_evidence,
)
from domain.project.access import ProjectAccessCaller


@dataclass(frozen=True, slots=True)
class CompareContractChangeRequest:
    """Explicit pair and profile. There is no newest-profile fallback."""

    project_id: str
    contract_id: str
    baseline_revision_id: str
    candidate_revision_id: str
    comparison_profile_id: str
    caller: ProjectAccessCaller


@dataclass(frozen=True, slots=True)
class CompareContractChangeResult:
    """Use-case outcome. Transient failures set ``retryable`` and write nothing."""

    availability: EvidenceAvailability
    evidence: ContractChangeEvidence | None
    retryable: bool


class CompareAndPersistContractChange:
    """Load revisions, normalize, compare, and persist one durable outcome."""

    def __init__(
        self,
        *,
        workspace_id: str,
        revisions: ContractRevisionStore,
        normalizer: SpecificationNormalizer,
        source: ContractChangeSource,
        evidence_store: ChangeEvidenceStore,
        authorizer: ContractChangeAuthorizer,
        profile: ComparisonProfileMetadata,
    ) -> None:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("workspace_id must be a non-empty string")
        self._workspace_id = workspace_id.strip()
        self._revisions = revisions
        self._normalizer = normalizer
        self._source = source
        self._evidence_store = evidence_store
        self._authorizer = authorizer
        self._profile = profile

    def execute(self, request: CompareContractChangeRequest) -> CompareContractChangeResult:
        profile_id = _require_profile(request.comparison_profile_id)
        if not self._authorizer.permit(
            workspace_id=self._workspace_id,
            project_id=request.project_id,
            action="compare",
            caller=request.caller,
        ):
            return _unavailable()
        if not _pair_ids(request):
            return _unavailable()
        existing = self._evidence_store.get_durable(
            project_id=request.project_id,
            contract_id=request.contract_id,
            baseline_revision_id=request.baseline_revision_id,
            candidate_revision_id=request.candidate_revision_id,
            comparison_profile_id=profile_id,
        )
        if existing is not None:
            return CompareContractChangeResult(
                availability=availability_for_evidence(existing.evidence),
                evidence=existing.evidence,
                retryable=False,
            )
        if profile_id != self._profile.comparison_profile_id:
            return _unavailable()
        baseline = self._revisions.get(request.baseline_revision_id)
        candidate = self._revisions.get(request.candidate_revision_id)
        if not _in_scope(baseline, request) or not _in_scope(candidate, request):
            return _unavailable()
        assert baseline is not None and candidate is not None
        base_spec, base_failure = _normalize(self._normalizer, baseline)
        cand_spec, cand_failure = _normalize(self._normalizer, candidate)
        if base_spec is not None:
            self._revisions.attach_normalized(
                baseline.revision_id,
                normalized_bytes=base_spec.normalized_bytes,
                normalized_fingerprint=base_spec.normalized_fingerprint,
                normalizer_version=self._profile.normalizer_version,
            )
        if cand_spec is not None:
            self._revisions.attach_normalized(
                candidate.revision_id,
                normalized_bytes=cand_spec.normalized_bytes,
                normalized_fingerprint=cand_spec.normalized_fingerprint,
                normalizer_version=self._profile.normalizer_version,
            )
        if base_failure is not None or cand_failure is not None:
            evidence = _normalization_evidence(
                baseline, candidate, base_failure, cand_failure, base_spec, cand_spec
            )
            stored = self._evidence_store.persist_durable(
                project_id=request.project_id,
                contract_id=request.contract_id,
                baseline_revision_id=request.baseline_revision_id,
                candidate_revision_id=request.candidate_revision_id,
                comparison_profile_id=profile_id,
                evidence=evidence,
                profile=self._profile,
            )
            return CompareContractChangeResult(
                availability=availability_for_evidence(stored.evidence),
                evidence=stored.evidence,
                retryable=False,
            )
        assert base_spec is not None and cand_spec is not None
        try:
            evidence = self._source.compare(baseline=base_spec, candidate=cand_spec)
        except TransientComparisonError:
            return CompareContractChangeResult(
                availability=EvidenceAvailability.UNAVAILABLE,
                evidence=None,
                retryable=True,
            )
        stored = self._evidence_store.persist_durable(
            project_id=request.project_id,
            contract_id=request.contract_id,
            baseline_revision_id=request.baseline_revision_id,
            candidate_revision_id=request.candidate_revision_id,
            comparison_profile_id=profile_id,
            evidence=evidence,
            profile=self._profile,
        )
        return CompareContractChangeResult(
            availability=availability_for_evidence(stored.evidence),
            evidence=stored.evidence,
            retryable=False,
        )


def _require_profile(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputRejectedError("comparison_profile_id is required")
    return value.strip()


def _pair_ids(request: CompareContractChangeRequest) -> bool:
    return bool(
        request.baseline_revision_id.strip() and request.candidate_revision_id.strip()
    )


def _unavailable() -> CompareContractChangeResult:
    return CompareContractChangeResult(
        availability=EvidenceAvailability.UNAVAILABLE,
        evidence=None,
        retryable=False,
    )


def _in_scope(
    revision: ContractRevision | None, request: CompareContractChangeRequest
) -> bool:
    return (
        revision is not None
        and revision.project_id == request.project_id
        and revision.contract_id == request.contract_id
    )


def _document(revision: ContractRevision) -> ContractDocumentInput:
    return ContractDocumentInput(
        raw_bytes=revision.original_bytes,
        media_hint="unknown",
        declared_format="unknown",
        content_fingerprint=revision.content_fingerprint,
        provenance=revision.provenance,
        referenced_documents=revision.referenced_documents,
    )


def _normalize(
    normalizer: SpecificationNormalizer, revision: ContractRevision
) -> tuple[NormalizedContractSpec | None, NormalizationFailure | None]:
    result = normalizer.normalize(_document(revision))
    if isinstance(result, NormalizationSuccess):
        return result.spec, None
    return None, result


def _normalization_evidence(
    baseline: ContractRevision,
    candidate: ContractRevision,
    base_failure: NormalizationFailure | None,
    cand_failure: NormalizationFailure | None,
    base_spec: NormalizedContractSpec | None,
    cand_spec: NormalizedContractSpec | None,
) -> ContractChangeEvidence:
    failure = base_failure or cand_failure
    assert failure is not None
    if base_failure is not None and cand_failure is not None:
        side = "both"
        message = f"baseline: {base_failure.message}; candidate: {cand_failure.message}"
        failure = NormalizationFailure(
            code=base_failure.code,
            message=message,
            input_fingerprint=base_failure.input_fingerprint,
            warnings=base_failure.warnings + cand_failure.warnings,
        )
    elif base_failure is not None:
        side = "baseline"
    else:
        side = "candidate"
    base_fp = (
        base_spec.normalized_fingerprint
        if base_spec is not None
        else baseline.content_fingerprint
    )
    cand_fp = (
        cand_spec.normalized_fingerprint
        if cand_spec is not None
        else candidate.content_fingerprint
    )
    return evidence_from_normalization_failure(
        failure,
        baseline_fingerprint=base_fp,
        candidate_fingerprint=cand_fp,
        failed_side=side,  # type: ignore[arg-type]
    )
