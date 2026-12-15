"""Case + planning-time evidence pack writers (prediction inputs only)."""

from __future__ import annotations

import pytest

from contracts.cases import CaseContractError, validate_case
from contracts.evidence import (
    EvidencePackError,
    write_case_definition,
    write_evidence_pack,
    validate_evidence_pack,
)


def _valid_case(**overrides):
    base = {
        "case_id": "case-1",
        "source_id": "SYN-1",
        "evidence_cutoff_at": "2024-01-01T00:00:00Z",
        "team_scope": "unknown",
        "core_dimensions": ["work_items", "requirements", "tests", "conflicts"],
    }
    base.update(overrides)
    return base


def _valid_pack(**overrides):
    base = {
        "case_id": "case-1",
        "source_id": "SYN-1",
        "evidence_cutoff_at": "2024-01-01T00:00:00Z",
        "planning_revision_id": "rev-1",
        "content_hash": "hash-1",
        "revision_at": "2023-12-01T00:00:00Z",
        "artifacts": [
            {
                "artifact_id": "art-1",
                "kind": "work_item",
                "revision_at": "2023-12-01T00:00:00Z",
            }
        ],
    }
    base.update(overrides)
    return base


def test_evidence_pack_requires_artifact_timestamps() -> None:
    with pytest.raises(EvidencePackError, match="revision_at|evidence_at"):
        validate_evidence_pack(
            _valid_pack(
                artifacts=[{"artifact_id": "art-1", "kind": "work_item"}]
            )
        )


def test_evidence_pack_requires_revision_identity() -> None:
    with pytest.raises(EvidencePackError, match="planning_revision_id|content_hash"):
        validate_evidence_pack(
            _valid_pack(planning_revision_id=None, content_hash=None)
        )


def test_non_reconstructable_pack_rejected() -> None:
    with pytest.raises(EvidencePackError, match="reconstruct"):
        validate_evidence_pack(
            _valid_pack(revision_at="2025-01-01T00:00:00Z")
        )


def test_gt_keys_rejected_on_case_writer(tmp_path) -> None:
    with pytest.raises(CaseContractError, match="GT|ground_truth|expected"):
        write_case_definition(
            tmp_path / "cases",
            _valid_case(ground_truth={"impacts": []}),
        )


def test_writers_persist_prediction_inputs_only(tmp_path) -> None:
    case_path = write_case_definition(tmp_path / "cases", _valid_case())
    pack_path = write_evidence_pack(
        tmp_path / "planning_time_evidence", _valid_pack()
    )
    assert case_path.exists()
    assert pack_path.exists()
    case = validate_case(__import__("json").loads(case_path.read_text()))
    pack = validate_evidence_pack(__import__("json").loads(pack_path.read_text()))
    assert case.case_id == "case-1"
    assert pack.planning_revision_id == "rev-1"
