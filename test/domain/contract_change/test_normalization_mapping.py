"""Deterministic NormalizationFailure → evidence mapping (ADR 0021 D5)."""

from __future__ import annotations

import pytest

from domain.contract_change.models import (
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    NormalizationFailure,
    NormalizationFailureCode,
    UnknownReasonCode,
    evidence_from_normalization_failure,
)

EXPECTED: dict[
    NormalizationFailureCode,
    tuple[CompatibilityClassification, UnknownReasonCode, ChangeStatus, Completeness],
] = {
    NormalizationFailureCode.NORMALIZATION_LOSS: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.NORMALIZATION_LOSS,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
    NormalizationFailureCode.UNSUPPORTED_VERSION: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.UNSUPPORTED_VERSION,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
    NormalizationFailureCode.UNSUPPORTED_FEATURE: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.UNSUPPORTED_FEATURE,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
    NormalizationFailureCode.CONVERSION_REQUIRED: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.UNSUPPORTED_FEATURE,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
    NormalizationFailureCode.INVALID_SPEC: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.COMPARISON_FAILED,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
    NormalizationFailureCode.PARSE_ERROR: (
        CompatibilityClassification.UNKNOWN,
        UnknownReasonCode.COMPARISON_FAILED,
        ChangeStatus.UNKNOWN,
        Completeness.COMPLETE,
    ),
}


@pytest.mark.parametrize("code", list(NormalizationFailureCode))
def test_every_failure_code_maps_to_locked_fields(
    code: NormalizationFailureCode,
) -> None:
    failure = NormalizationFailure(
        code=code, message=f"msg:{code.value}", input_fingerprint="in-fp"
    )
    evidence = evidence_from_normalization_failure(
        failure,
        baseline_fingerprint="base-fp",
        candidate_fingerprint="cand-fp",
    )
    classification, reason, status, completeness = EXPECTED[code]
    assert evidence.classification is classification
    assert evidence.reason_code is reason
    assert evidence.change_status is status
    assert evidence.completeness is completeness
    assert evidence.changes == ()
    assert evidence.detector == "orchestration"
    assert evidence.classification is not CompatibilityClassification.NON_BREAKING
