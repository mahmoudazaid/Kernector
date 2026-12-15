"""Case contract: prediction inputs exclude GT; team_scope fail-closed."""

from __future__ import annotations

import pytest

from contracts.cases import CaseContractError, validate_case


def _valid_case(**overrides):
    base = {
        "case_id": "sn-001",
        "source_id": "SHN-157",
        "evidence_cutoff_at": "2026-06-01T00:00:00Z",
        "team_scope": "unknown",
        "core_dimensions": ["work_items", "requirements", "tests"],
    }
    base.update(overrides)
    return base


def test_validate_case_accepts_minimal_core_case() -> None:
    case = validate_case(_valid_case())
    assert case.case_id == "sn-001"
    assert case.team_scope == "unknown"


def test_validate_case_rejects_gt_fields_on_prediction_case() -> None:
    with pytest.raises(CaseContractError, match="GT fields"):
        validate_case(_valid_case(expected_impacts=[{"id": "SHN-1"}]))


def test_validate_case_rejects_invented_team_scope() -> None:
    with pytest.raises(CaseContractError, match="team_scope"):
        validate_case(_valid_case(team_scope="inventory-team"))


def test_validate_case_requires_evidence_cutoff() -> None:
    raw = _valid_case()
    del raw["evidence_cutoff_at"]
    with pytest.raises(CaseContractError, match="evidence_cutoff_at"):
        validate_case(raw)
