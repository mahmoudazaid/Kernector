"""Constructor invariants for contract_change DTOs (ADR 0021 D6)."""

from __future__ import annotations

import pytest

from domain.contract_change.models import (
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    NormalizationFailure,
    NormalizationFailureCode,
    NormalizationFidelity,
    NormalizationSuccess,
    UnknownReasonCode,
)
from domain.errors import DomainValidationError
from test.domain.contract_change.conftest import make_spec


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
    with pytest.raises(DomainValidationError, match="breaking items"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.UNCHANGED,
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
