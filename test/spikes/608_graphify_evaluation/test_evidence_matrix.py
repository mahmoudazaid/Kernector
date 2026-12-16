"""Seam 1: seven-check evidence matrix contract."""

from __future__ import annotations

import pytest

from spike608_contracts.evidence_matrix import (
    EvidenceMatrixError,
    unknown_as_no,
    validate_matrix,
    validate_seven_check,
)


def _cell(check_id: int, **overrides):
    base = {
        "check_id": check_id,
        "answer": "unknown",
        "evidence_tier": "declared",
        "surface": "hosted",
        "availability_status": "unverified",
        "sources": ["https://example.com"],
        "notes": "",
    }
    base.update(overrides)
    return base


def test_unknown_answer_fails_closed_as_no() -> None:
    assert unknown_as_no("unknown") is False
    record = validate_seven_check(_cell(1, answer="unknown"))
    assert record.answer is False


def test_cli_cannot_claim_yes_for_hosted_jira_checks() -> None:
    with pytest.raises(EvidenceMatrixError, match="CLI surface cannot claim yes"):
        validate_seven_check(
            _cell(
                2,
                answer=True,
                surface="cli",
                availability_status="measured",
                evidence_tier="runtime_verified",
            )
        )


def test_matrix_requires_all_seven_checks() -> None:
    with pytest.raises(EvidenceMatrixError, match="missing check_ids"):
        validate_matrix([_cell(1), _cell(2)])


def test_full_matrix_accepts_mixed_surfaces() -> None:
    records = [
        _cell(1, surface="hosted", availability_status="unverified"),
        _cell(2, surface="hosted", availability_status="unverified"),
        _cell(3, surface="hosted", availability_status="unverified"),
        _cell(
            4,
            answer=True,
            surface="cli",
            availability_status="measured",
            evidence_tier="runtime_verified",
        ),
        _cell(
            5,
            answer=True,
            surface="cli",
            availability_status="measured",
            evidence_tier="runtime_verified",
        ),
        _cell(
            6,
            answer=True,
            surface="cli",
            availability_status="measured",
            evidence_tier="runtime_verified",
        ),
        _cell(7, answer=False, surface="cli", availability_status="measured"),
    ]
    validated = validate_matrix(records)
    assert len(validated) == 7
    assert validated[0].answer is False
