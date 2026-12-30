"""Gate A field invariants (ADR 0021 D7 amendment)."""

from __future__ import annotations

import pytest

from domain.contract_change.models import (
    MAX_CHANGE_VALUE_CHARS,
    ChangeCategory,
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    NormalizationFailure,
    NormalizationFailureCode,
    UnknownReasonCode,
    evidence_from_normalization_failure,
)
from domain.errors import DomainValidationError


def _item(**overrides: object) -> ContractChangeItem:
    payload: dict[str, object] = {
        "change_id": "api-path-removed-without-deprecation",
        "location": "GET /items",
        "classification": CompatibilityClassification.BREAKING,
        "severity": "err",
        "summary": "removed",
        "provenance": "oasdiff:api-path-removed-without-deprecation",
        "category": ChangeCategory.ENDPOINT_REMOVED,
        "operation": "GET",
        "field_path": "/paths/~1items",
    }
    payload.update(overrides)
    return ContractChangeItem(**payload)  # type: ignore[arg-type]


def test_engine_fields_must_be_paired() -> None:
    with pytest.raises(DomainValidationError, match="engine_name and engine_version"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.UNKNOWN,
            reason_code=UnknownReasonCode.COMPARISON_FAILED,
            change_status=ChangeStatus.UNKNOWN,
            completeness=Completeness.COMPLETE,
            detector="oasdiff@1.44.0",
            engine_name="oasdiff",
        )


def test_detector_must_match_engine_pair() -> None:
    with pytest.raises(DomainValidationError, match="detector"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="a",
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.UNCHANGED,
            completeness=Completeness.COMPLETE,
            detector="orchestration",
            engine_name="oasdiff",
            engine_version="1.44.0",
        )


def test_failed_side_requires_unknown_and_message() -> None:
    with pytest.raises(DomainValidationError, match="failed_side"):
        ContractChangeEvidence(
            baseline_fingerprint="a",
            candidate_fingerprint="b",
            classification=CompatibilityClassification.BREAKING,
            change_status=ChangeStatus.CHANGED,
            completeness=Completeness.COMPLETE,
            detector="oasdiff@1.44.0",
            engine_name="oasdiff",
            engine_version="1.44.0",
            changes=(_item(),),
            failed_side="engine",
            failure_message="nope",
        )


def test_previous_value_is_truncated() -> None:
    item = _item(
        classification=CompatibilityClassification.NON_BREAKING,
        severity="info",
        previous_value="x" * (MAX_CHANGE_VALUE_CHARS + 20),
        new_value="y",
    )
    assert item.previous_value is not None
    assert len(item.previous_value) == MAX_CHANGE_VALUE_CHARS


def test_empty_operation_rejected() -> None:
    with pytest.raises(DomainValidationError, match="operation"):
        _item(operation="  ")


def test_normalization_failure_keeps_message_without_engine() -> None:
    failure = NormalizationFailure(
        code=NormalizationFailureCode.CONVERSION_REQUIRED,
        message="needs swagger conversion",
        input_fingerprint="in",
    )
    evidence = evidence_from_normalization_failure(
        failure,
        baseline_fingerprint="b",
        candidate_fingerprint="c",
        failed_side="baseline",
    )
    assert evidence.engine_name is None
    assert evidence.engine_version is None
    assert evidence.detector == "orchestration"
    assert evidence.failure_message == "needs swagger conversion"
    assert evidence.failed_side == "baseline"
    assert evidence.reason_code is UnknownReasonCode.UNSUPPORTED_FEATURE
    assert evidence.classification is CompatibilityClassification.UNKNOWN


def test_change_category_values() -> None:
    assert {item.value for item in ChangeCategory} == {
        "endpoint_removed",
        "endpoint_modified",
        "endpoint_added",
        "request_schema",
        "response_schema",
        "field_added",
        "field_removed",
        "required_optional",
        "type_format",
        "auth_security",
        "http_status",
        "parameter_validation",
        "other",
        "unknown",
    }
