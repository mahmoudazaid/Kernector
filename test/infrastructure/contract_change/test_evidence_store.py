"""Durable change-evidence store (#738)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from domain.contract_change.models import (
    ChangeCategory,
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    EvidenceAvailability,
    UnknownReasonCode,
)
from domain.contract_change.revisions import ComparisonProfileMetadata
from infrastructure.contract_change.errors import ContractChangeStoreError
from infrastructure.contract_change.profile import PRODUCTION_PROFILE
from infrastructure.contract_change.sql_evidence_store import SqlChangeEvidenceStore


def _profile(profile_id: str) -> ComparisonProfileMetadata:
    return ComparisonProfileMetadata(
        comparison_profile_id=profile_id,
        engine_name="oasdiff",
        engine_version="1.44.0",
        image_digest=PRODUCTION_PROFILE.image_digest,
        mapper_version="mapper.v1",
        normalizer_version="normalizer.v1",
        coverage_matrix_id="opaque_unreported.v1",
    )


def _breaking() -> ContractChangeEvidence:
    return ContractChangeEvidence(
        baseline_fingerprint="base",
        candidate_fingerprint="cand",
        classification=CompatibilityClassification.BREAKING,
        change_status=ChangeStatus.CHANGED,
        completeness=Completeness.COMPLETE,
        detector="oasdiff@1.44.0",
        engine_name="oasdiff",
        engine_version="1.44.0",
        changes=(
            ContractChangeItem(
                change_id="api-path-removed-without-deprecation",
                location="GET /items",
                classification=CompatibilityClassification.BREAKING,
                severity="err",
                summary="removed",
                provenance="oasdiff:api-path-removed-without-deprecation",
                category=ChangeCategory.ENDPOINT_REMOVED,
            ),
        ),
    )


def _persist(store: SqlChangeEvidenceStore, profile_id: str, evidence: ContractChangeEvidence):
    return store.persist_durable(
        project_id="proj",
        contract_id="api",
        baseline_revision_id="rev_b",
        candidate_revision_id="rev_c",
        comparison_profile_id=profile_id,
        evidence=evidence,
        profile=_profile(profile_id),
    )


def test_persist_is_idempotent_and_keeps_profile_history(tmp_path: Path) -> None:
    store = SqlChangeEvidenceStore(tmp_path / "cc.sqlite", "ws-a")
    profile_a = "oasdiff@1.44.0+mapper.v1+opaque.v1"
    profile_b = "oasdiff@1.44.0+mapper.v2+opaque.v1"
    first = _persist(store, profile_a, _breaking())
    second = _persist(store, profile_a, _breaking())
    _persist(store, profile_b, _breaking())
    assert second.evidence.changes == first.evidence.changes
    assert (
        store.get_comparison_evidence(
            project_id="proj",
            contract_id="api",
            baseline_revision_id="rev_b",
            candidate_revision_id="rev_c",
            comparison_profile_id=profile_a,
        ).availability
        is EvidenceAvailability.AVAILABLE
    )
    missing = store.get_comparison_evidence(
        project_id="proj",
        contract_id="api",
        baseline_revision_id="rev_b",
        candidate_revision_id="rev_c",
        comparison_profile_id="missing-profile",
    )
    assert missing.availability is EvidenceAvailability.UNAVAILABLE
    assert missing.evidence is None


def test_unknown_evidence_reads_as_unknown(tmp_path: Path) -> None:
    store = SqlChangeEvidenceStore(tmp_path / "cc.sqlite", "ws-a")
    evidence = ContractChangeEvidence(
        baseline_fingerprint="base",
        candidate_fingerprint="cand",
        classification=CompatibilityClassification.UNKNOWN,
        reason_code=UnknownReasonCode.UNCONFIRMED_CHANGE,
        change_status=ChangeStatus.UNKNOWN,
        completeness=Completeness.COMPLETE,
        detector="oasdiff@1.44.0",
        engine_name="oasdiff",
        engine_version="1.44.0",
        comparison_limitations=("opaque_surface_mismatch",),
    )
    profile_id = "oasdiff@1.44.0+mapper.v1+opaque.v1"
    _persist(store, profile_id, evidence)
    result = store.get_comparison_evidence(
        project_id="proj",
        contract_id="api",
        baseline_revision_id="rev_b",
        candidate_revision_id="rev_c",
        comparison_profile_id=profile_id,
    )
    assert result.availability is EvidenceAvailability.UNKNOWN
    assert result.evidence is not None
    assert result.evidence.classification is CompatibilityClassification.UNKNOWN


def test_item_insert_failure_rolls_back_summary(tmp_path: Path) -> None:
    store = SqlChangeEvidenceStore(tmp_path / "cc.sqlite", "ws-a")

    def boom(*_args, **_kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    store._insert_items = boom  # type: ignore[method-assign]
    with pytest.raises(ContractChangeStoreError):
        _persist(store, "oasdiff@1.44.0+mapper.v1+opaque.v1", _breaking())
    assert (
        store.get_durable(
            project_id="proj",
            contract_id="api",
            baseline_revision_id="rev_b",
            candidate_revision_id="rev_c",
            comparison_profile_id="oasdiff@1.44.0+mapper.v1+opaque.v1",
        )
        is None
    )


def test_concurrent_persist_keeps_a_single_row(tmp_path: Path) -> None:
    store = SqlChangeEvidenceStore(tmp_path / "cc.sqlite", "ws-a")
    profile_id = "oasdiff@1.44.0+mapper.v1+opaque.v1"
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def _worker() -> None:
        try:
            barrier.wait(timeout=5)
            _persist(store, profile_id, _breaking())
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    stored = store.get_durable(
        project_id="proj",
        contract_id="api",
        baseline_revision_id="rev_b",
        candidate_revision_id="rev_c",
        comparison_profile_id=profile_id,
    )
    assert stored is not None
    assert len(stored.evidence.changes) == 1


def test_cross_workspace_evidence_is_invisible(tmp_path: Path) -> None:
    path = tmp_path / "cc.sqlite"
    left = SqlChangeEvidenceStore(path, "ws-a")
    right = SqlChangeEvidenceStore(path, "ws-b")
    profile_id = "oasdiff@1.44.0+mapper.v1+opaque.v1"
    _persist(left, profile_id, _breaking())
    assert (
        right.get_comparison_evidence(
            project_id="proj",
            contract_id="api",
            baseline_revision_id="rev_b",
            candidate_revision_id="rev_c",
            comparison_profile_id=profile_id,
        ).availability
        is EvidenceAvailability.UNAVAILABLE
    )
