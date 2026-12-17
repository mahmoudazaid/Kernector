"""Fake SpecificationNormalizer and ContractChangeSource (synthetic only)."""

from __future__ import annotations

from domain.contract_change.models import (
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    ContractDocumentInput,
    NormalizationFailure,
    NormalizationFailureCode,
    NormalizationFidelity,
    NormalizationSuccess,
    NormalizedContractSpec,
    UnknownReasonCode,
    rollup_evidence,
)
from domain.contract_change.ports import ContractChangeSource, SpecificationNormalizer
from test.domain.contract_change.conftest import make_document, make_spec


class FakeNormalizer:
    """In-memory normalizer for synthetic contract tests."""

    def __init__(
        self,
        *,
        mode: str = "success",
        failure_code: NormalizationFailureCode = NormalizationFailureCode.PARSE_ERROR,
    ) -> None:
        self.mode = mode
        self.failure_code = failure_code

    def normalize(
        self, document: ContractDocumentInput
    ) -> NormalizationSuccess | NormalizationFailure:
        if self.mode == "lossy":
            return NormalizationFailure(
                code=NormalizationFailureCode.NORMALIZATION_LOSS,
                message="lossy conversion",
                input_fingerprint=document.content_fingerprint,
                warnings=("dropped extension",),
            )
        if self.mode == "failure":
            return NormalizationFailure(
                code=self.failure_code,
                message=f"failed:{self.failure_code.value}",
                input_fingerprint=document.content_fingerprint,
            )
        if document.declared_format == "swagger_2":
            return NormalizationFailure(
                code=NormalizationFailureCode.CONVERSION_REQUIRED,
                message="swagger 2 requires converter",
                input_fingerprint=document.content_fingerprint,
            )
        return NormalizationSuccess(spec=make_spec(document))


class FakeChangeSource:
    """In-memory change source for synthetic contract tests."""

    def __init__(self, *, scenario: str = "unchanged") -> None:
        self.scenario = scenario

    def compare(
        self,
        *,
        baseline: NormalizedContractSpec,
        candidate: NormalizedContractSpec,
    ) -> ContractChangeEvidence:
        if self.scenario == "failed":
            return ContractChangeEvidence(
                baseline_fingerprint=baseline.normalized_fingerprint,
                candidate_fingerprint=candidate.normalized_fingerprint,
                classification=CompatibilityClassification.UNKNOWN,
                reason_code=UnknownReasonCode.COMPARISON_FAILED,
                change_status=ChangeStatus.UNKNOWN,
                completeness=Completeness.COMPLETE,
                detector="fake",
            )
        if self.scenario == "warn_only":
            return rollup_evidence(
                baseline_fingerprint=baseline.normalized_fingerprint,
                candidate_fingerprint=candidate.normalized_fingerprint,
                changes=(
                    ContractChangeItem(
                        change_id="w1",
                        location="/paths/~1x",
                        classification=CompatibilityClassification.UNKNOWN,
                        severity="warn",
                        summary="warn-only finding",
                        provenance="fake",
                    ),
                ),
                completeness=Completeness.COMPLETE,
                detector="fake",
            )
        if self.scenario == "breaking":
            return rollup_evidence(
                baseline_fingerprint=baseline.normalized_fingerprint,
                candidate_fingerprint=candidate.normalized_fingerprint,
                changes=(
                    ContractChangeItem(
                        change_id="b1",
                        location="/paths/~1pets/get",
                        classification=CompatibilityClassification.BREAKING,
                        severity="err",
                        summary="removed operation",
                        provenance="fake",
                    ),
                ),
                completeness=Completeness.COMPLETE,
                detector="fake",
            )
        if self.scenario == "non_breaking":
            return rollup_evidence(
                baseline_fingerprint=baseline.normalized_fingerprint,
                candidate_fingerprint=candidate.normalized_fingerprint,
                changes=(
                    ContractChangeItem(
                        change_id="n1",
                        location="/info/description",
                        classification=CompatibilityClassification.NON_BREAKING,
                        severity="info",
                        summary="description change",
                        provenance="fake",
                    ),
                ),
                completeness=Completeness.COMPLETE,
                detector="fake",
            )
        return rollup_evidence(
            baseline_fingerprint=baseline.normalized_fingerprint,
            candidate_fingerprint=candidate.normalized_fingerprint,
            changes=(),
            completeness=Completeness.COMPLETE,
            detector="fake",
        )


def test_fake_normalizer_satisfies_protocol() -> None:
    normalizer: SpecificationNormalizer = FakeNormalizer()
    result = normalizer.normalize(make_document())
    assert isinstance(result, NormalizationSuccess)


def test_fake_normalizer_lossy_never_success() -> None:
    result = FakeNormalizer(mode="lossy").normalize(make_document())
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.NORMALIZATION_LOSS


def test_fake_normalizer_swagger_conversion_required() -> None:
    doc = make_document(declared_format="swagger_2")
    result = FakeNormalizer().normalize(doc)
    assert isinstance(result, NormalizationFailure)
    assert result.code is NormalizationFailureCode.CONVERSION_REQUIRED


def test_fake_change_source_paths() -> None:
    source: ContractChangeSource = FakeChangeSource(scenario="breaking")
    base = make_spec()
    cand = make_spec(make_document(b'{"openapi":"3.0.3","info":{"title":"x","version":"2"},"paths":{}}'))
    evidence = source.compare(baseline=base, candidate=cand)
    assert evidence.classification is CompatibilityClassification.BREAKING
    assert evidence.change_status is ChangeStatus.CHANGED


def test_warn_only_complete_not_incomplete() -> None:
    evidence = FakeChangeSource(scenario="warn_only").compare(
        baseline=make_spec(), candidate=make_spec()
    )
    assert evidence.completeness is Completeness.COMPLETE
    assert evidence.reason_code is UnknownReasonCode.UNCONFIRMED_CHANGE
    assert evidence.change_status is ChangeStatus.UNKNOWN


def test_rollup_warn_only_is_unconfirmed_change() -> None:
    evidence = rollup_evidence(
        baseline_fingerprint="a",
        candidate_fingerprint="b",
        changes=(
            ContractChangeItem(
                change_id="w1",
                location="/paths/~1x",
                classification=CompatibilityClassification.UNKNOWN,
                severity="warn",
                summary="warn-only finding",
                provenance="fake",
            ),
        ),
        completeness=Completeness.COMPLETE,
        detector="fake",
    )
    assert evidence.classification is CompatibilityClassification.UNKNOWN
    assert evidence.reason_code is UnknownReasonCode.UNCONFIRMED_CHANGE
    assert evidence.change_status is ChangeStatus.UNKNOWN


def test_rollup_mixed_non_breaking_and_unknown_is_unconfirmed() -> None:
    evidence = rollup_evidence(
        baseline_fingerprint="a",
        candidate_fingerprint="b",
        changes=(
            ContractChangeItem(
                change_id="n1",
                location="/info/description",
                classification=CompatibilityClassification.NON_BREAKING,
                severity="info",
                summary="description change",
                provenance="fake",
            ),
            ContractChangeItem(
                change_id="w1",
                location="/paths/~1x",
                classification=CompatibilityClassification.UNKNOWN,
                severity="warn",
                summary="warn finding",
                provenance="fake",
            ),
        ),
        completeness=Completeness.COMPLETE,
        detector="fake",
    )
    assert evidence.classification is CompatibilityClassification.UNKNOWN
    assert evidence.reason_code is UnknownReasonCode.UNCONFIRMED_CHANGE
    assert evidence.change_status is ChangeStatus.UNKNOWN


def test_rollup_breaking_with_comparison_failed_is_incomplete() -> None:
    evidence = rollup_evidence(
        baseline_fingerprint="a",
        candidate_fingerprint="b",
        changes=(
            ContractChangeItem(
                change_id="b1",
                location="GET /x",
                classification=CompatibilityClassification.BREAKING,
                severity="err",
                summary="path removed",
                provenance="fake",
            ),
        ),
        completeness=Completeness.COMPLETE,
        detector="fake",
        unsuccessful_reason=UnknownReasonCode.COMPARISON_FAILED,
    )
    assert evidence.classification is CompatibilityClassification.BREAKING
    assert evidence.completeness is Completeness.INCOMPLETE
    assert evidence.reason_code is None


def test_rollup_empty_diff_with_fingerprint_mismatch_is_unconfirmed() -> None:
    evidence = rollup_evidence(
        baseline_fingerprint="a",
        candidate_fingerprint="b",
        changes=(),
        completeness=Completeness.COMPLETE,
        detector="fake",
    )
    assert evidence.classification is CompatibilityClassification.UNKNOWN
    assert evidence.reason_code is UnknownReasonCode.UNCONFIRMED_CHANGE
    assert evidence.change_status is ChangeStatus.UNKNOWN


def test_rollup_empty_diff_with_matching_fingerprints_is_unchanged() -> None:
    evidence = rollup_evidence(
        baseline_fingerprint="same",
        candidate_fingerprint="same",
        changes=(),
        completeness=Completeness.COMPLETE,
        detector="fake",
    )
    assert evidence.classification is CompatibilityClassification.NON_BREAKING
    assert evidence.change_status is ChangeStatus.UNCHANGED
