"""Constructor invariants for contract_change DTOs (ADR 0021 D6)."""

from __future__ import annotations

import pytest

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
    UnknownReasonCode,
)
from domain.errors import DomainValidationError
from test.domain.contract_change.conftest import make_document, make_spec


def _item(
    classification: CompatibilityClassification = CompatibilityClassification.NON_BREAKING,
    *,
    severity: str = "info",
    change_id: str = "c1",
) -> ContractChangeItem:
    return ContractChangeItem(
        change_id=change_id,
        location="/paths/~1pets/get",
        classification=classification,
        severity=severity,  # type: ignore[arg-type]
        summary="sample",
        provenance="synthetic",
    )


def test_normalization_success_rejects_lossy_fidelity() -> None:
    with pytest.raises(DomainValidationError, match="exact or equivalent"):
        NormalizationSuccess(spec=make_spec(fidelity=NormalizationFidelity.LOSSY))


@pytest.mark.parametrize(
    "fidelity",
    [NormalizationFidelity.EXACT, NormalizationFidelity.EQUIVALENT],
)
def test_normalization_success_accepts_lossless(
    fidelity: NormalizationFidelity,
) -> None:
    result = NormalizationSuccess(spec=make_spec(fidelity=fidelity))
    assert result.spec.fidelity is fidelity


def test_unknown_without_reason_rejected() -> None:
    with pytest.raises(DomainValidationError, match="reason_code"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.UNKNOWN,
            reason_code=None,
            change_status=ChangeStatus.UNKNOWN,
            completeness=Completeness.COMPLETE,
            detector="test",
        )


def test_non_breaking_with_reason_rejected() -> None:
    with pytest.raises(DomainValidationError, match="reason_code"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.NON_BREAKING,
            reason_code=UnknownReasonCode.COMPARISON_FAILED,
            change_status=ChangeStatus.CHANGED,
            completeness=Completeness.COMPLETE,
            detector="test",
            changes=(_item(),),
        )


def test_non_breaking_incomplete_rejected() -> None:
    with pytest.raises(DomainValidationError, match="completeness"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.CHANGED,
            completeness=Completeness.INCOMPLETE,
            detector="test",
            changes=(_item(),),
        )


def test_breaking_unchanged_rejected() -> None:
    with pytest.raises(DomainValidationError):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.BREAKING,
            change_status=ChangeStatus.UNCHANGED,
            completeness=Completeness.COMPLETE,
            detector="test",
            changes=(_item(CompatibilityClassification.BREAKING),),
        )


def test_changed_with_unknown_classification_rejected() -> None:
    with pytest.raises(DomainValidationError):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.UNKNOWN,
            reason_code=UnknownReasonCode.COMPARISON_FAILED,
            change_status=ChangeStatus.CHANGED,
            completeness=Completeness.COMPLETE,
            detector="test",
        )


def test_unchanged_forbids_breaking_items() -> None:
    # Breaking item on non_breaking evidence is rejected first; either message
    # proves the contradictory evidence cannot be constructed.
    with pytest.raises(
        DomainValidationError,
        match="breaking items require classification=breaking|change items",
    ):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.UNCHANGED,
            completeness=Completeness.COMPLETE,
            detector="test",
            changes=(_item(CompatibilityClassification.BREAKING),),
        )


def test_unchanged_forbids_any_change_items() -> None:
    with pytest.raises(DomainValidationError, match="change items"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.UNCHANGED,
            completeness=Completeness.COMPLETE,
            detector="test",
            changes=(_item(CompatibilityClassification.NON_BREAKING),),
        )


def test_breaking_requires_at_least_one_breaking_item() -> None:
    with pytest.raises(DomainValidationError, match="at least one breaking"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.BREAKING,
            change_status=ChangeStatus.CHANGED,
            completeness=Completeness.COMPLETE,
            detector="test",
            changes=(_item(CompatibilityClassification.NON_BREAKING),),
        )


def test_non_breaking_changed_rejects_breaking_item() -> None:
    with pytest.raises(DomainValidationError, match="breaking items require"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.CHANGED,
            completeness=Completeness.COMPLETE,
            detector="test",
            changes=(_item(CompatibilityClassification.BREAKING),),
        )


def test_non_breaking_changed_rejects_unknown_item() -> None:
    with pytest.raises(DomainValidationError, match="unknown items"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.CHANGED,
            completeness=Completeness.COMPLETE,
            detector="test",
            changes=(_item(CompatibilityClassification.UNKNOWN, severity="warn"),),
        )


def test_unknown_comparison_failed_rejects_breaking_item() -> None:
    with pytest.raises(DomainValidationError, match="breaking items require"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.UNKNOWN,
            reason_code=UnknownReasonCode.COMPARISON_FAILED,
            change_status=ChangeStatus.UNKNOWN,
            completeness=Completeness.COMPLETE,
            detector="test",
            changes=(_item(CompatibilityClassification.BREAKING),),
        )


def test_breaking_may_be_incomplete() -> None:
    evidence = ContractChangeEvidence(
        baseline_fingerprint="a",
        candidate_fingerprint="b",
        classification=CompatibilityClassification.BREAKING,
        change_status=ChangeStatus.CHANGED,
        completeness=Completeness.INCOMPLETE,
        detector="test",
        changes=(_item(CompatibilityClassification.BREAKING, severity="err"),),
    )
    assert evidence.completeness is Completeness.INCOMPLETE


def test_warn_severity_with_complete_is_valid() -> None:
    evidence = ContractChangeEvidence(
        baseline_fingerprint="a",
        candidate_fingerprint="b",
        classification=CompatibilityClassification.UNKNOWN,
        reason_code=UnknownReasonCode.UNCONFIRMED_CHANGE,
        change_status=ChangeStatus.UNKNOWN,
        completeness=Completeness.COMPLETE,
        detector="test",
        changes=(_item(severity="warn"),),
    )
    assert evidence.completeness is Completeness.COMPLETE
    assert evidence.changes[0].severity == "warn"


def test_identical_unchanged_valid() -> None:
    evidence = ContractChangeEvidence(
        baseline_fingerprint="a",
        candidate_fingerprint="a",
        classification=CompatibilityClassification.NON_BREAKING,
        change_status=ChangeStatus.UNCHANGED,
        completeness=Completeness.COMPLETE,
        detector="test",
        changes=(),
    )
    assert evidence.change_status is ChangeStatus.UNCHANGED


def test_normalization_failure_requires_message() -> None:
    with pytest.raises(DomainValidationError):
        NormalizationFailure(
            code=NormalizationFailureCode.PARSE_ERROR,
            message="",
            input_fingerprint="fp",
        )


def test_normalization_failure_rejects_non_string_warnings() -> None:
    with pytest.raises(DomainValidationError, match="warnings"):
        NormalizationFailure(
            code=NormalizationFailureCode.PARSE_ERROR,
            message="bad",
            input_fingerprint="fp",
            warnings=(1, None),  # type: ignore[arg-type]
        )


def test_contract_document_input_stores_bytes_copy() -> None:
    from domain.contract_change.models import fingerprint_contract_document

    buf = bytearray(b'{"openapi":"3.0.3"}')
    document = ContractDocumentInput(
        raw_bytes=buf,
        media_hint="json",
        declared_format="openapi_3_0",
        content_fingerprint=fingerprint_contract_document(bytes(buf)),
        provenance=make_document().provenance,
    )
    buf.extend(b"mutated")
    assert document.raw_bytes == b'{"openapi":"3.0.3"}'
    assert isinstance(document.raw_bytes, bytes)
    hash(document)


def test_unchanged_requires_equal_fingerprints() -> None:
    with pytest.raises(DomainValidationError, match="equal .* fingerprints"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.UNCHANGED,
            completeness=Completeness.COMPLETE,
            detector="test",
            changes=(),
        )


def test_changed_requires_at_least_one_item() -> None:
    with pytest.raises(DomainValidationError, match="at least one change item"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.CHANGED,
            completeness=Completeness.COMPLETE,
            detector="test",
            changes=(),
        )


def test_content_fingerprint_must_match_helper() -> None:
    with pytest.raises(DomainValidationError, match="content_fingerprint"):
        ContractDocumentInput(
            raw_bytes=b'{"openapi":"3.0.3"}',
            media_hint="json",
            declared_format="openapi_3_0",
            content_fingerprint="not-the-real-hash",
            provenance=make_document().provenance,
        )


def test_normalized_spec_stores_bytes_copy() -> None:
    from domain.contract_change.models import NormalizedContractSpec

    buf = bytearray(b'{"openapi":"3.0.3","paths":{}}')
    template = make_spec()
    copied = NormalizedContractSpec(
        normalized_bytes=buf,
        normalized_format=template.normalized_format,
        openapi_version=template.openapi_version,
        fidelity=template.fidelity,
        warnings=template.warnings,
        original=template.original,
        normalized_fingerprint=template.normalized_fingerprint,
    )
    buf.extend(b"mutated")
    assert copied.normalized_bytes == b'{"openapi":"3.0.3","paths":{}}'
    assert isinstance(copied.normalized_bytes, bytes)
    hash(copied)
