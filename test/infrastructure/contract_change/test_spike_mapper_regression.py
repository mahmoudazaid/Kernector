"""Replay spike evidence engine outputs through the production mapper.

Label-blind: only stored exit/stdout/stderr/timeout/fingerprints and a
content-derived opaque mismatch (from fixtures) are fed in. Expected
classification comes from the spike ``mapped`` block.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from domain.contract_change.models import (
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    UnknownReasonCode,
)
from infrastructure.contract_change.classify import classify_oasdiff_result
from infrastructure.contract_change.opaque import opaque_surfaces_differ

SPIKE_ROOT = (
    Path(__file__).resolve().parents[3] / "docs/spikes/735-api-contract-change"
)
EVIDENCE_CASES = SPIKE_ROOT / "evidence/cases"
FIXTURES = SPIKE_ROOT / "fixtures"

_SAMPLE_IDS = (
    "breaking_00",
    "breaking_05",
    "non_breaking_00",
    "unchanged_00",
    "warn_only_00",
    "title_only_empty_diff",
    "known_limit_servers",
    "known_limit_info_plus_opaque",
    "empty_object",
    "swagger2_raw",
)


@pytest.mark.parametrize("case_id", _SAMPLE_IDS)
def test_production_mapper_matches_spike_mapped_classification(case_id: str) -> None:
    path = EVIDENCE_CASES / f"{case_id}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    staged = payload.get("staged") or {}
    baseline = staged.get("baseline") or {}
    candidate = staged.get("candidate") or {}
    baseline_fp = str(baseline.get("sha256") or "baseline")
    candidate_fp = str(candidate.get("sha256") or "candidate")

    fixture_dir = FIXTURES / case_id
    opaque_mismatch: bool | None = None
    if (fixture_dir / "baseline.json").is_file() and (
        fixture_dir / "candidate.json"
    ).is_file():
        opaque_mismatch = opaque_surfaces_differ(
            (fixture_dir / "baseline.json").read_bytes(),
            (fixture_dir / "candidate.json").read_bytes(),
        )

    failed_side = payload.get("failed_side")
    result = classify_oasdiff_result(
        exit_code=payload.get("exit_code"),
        stdout=payload.get("stdout") or "",
        stderr=payload.get("stderr") or "",
        timed_out=bool(payload.get("timed_out")),
        truncated=bool(payload.get("truncated")),
        transient=False,
        precheck_reason=payload.get("precheck_reason"),
        baseline_fingerprint=baseline_fp,
        candidate_fingerprint=candidate_fp,
        opaque_mismatch=opaque_mismatch,
        failed_side=failed_side
        if failed_side in ("baseline", "candidate", "both", "engine")
        else None,
    )
    expected = payload["mapped"]
    assert result.durable is True
    assert result.evidence is not None
    evidence = result.evidence
    assert evidence.classification is CompatibilityClassification(
        expected["classification"]
    )
    assert evidence.change_status is ChangeStatus(expected["change_status"])
    assert evidence.completeness is Completeness(expected["completeness"])
    if expected["reason_code"] is None:
        assert evidence.reason_code is None
    else:
        assert evidence.reason_code is UnknownReasonCode(expected["reason_code"])
