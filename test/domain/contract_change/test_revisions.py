"""Revision and read-result models (#737 / #738)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from domain.contract_change.models import (
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    ContractDocumentProvenance,
    EvidenceAvailability,
    ReferencedContractDocument,
)
from domain.contract_change.revisions import (
    ComparisonPairSelection,
    ContractRevision,
    ContractRevisionDraft,
    EvidenceReadResult,
    availability_for_evidence,
)
from domain.errors import DomainValidationError
from test.domain.contract_change.conftest import make_document


def test_draft_fingerprint_changes_when_bytes_change() -> None:
    provenance = ContractDocumentProvenance(source_kind="upload")
    first = ContractRevisionDraft(
        project_id="proj",
        contract_id="api",
        original_bytes=b'{"openapi":"3.0.3"}',
        provenance=provenance,
    )
    second = ContractRevisionDraft(
        project_id="proj",
        contract_id="api",
        original_bytes=b'{"openapi":"3.1.0"}',
        provenance=provenance,
    )
    assert first.content_fingerprint != second.content_fingerprint


def test_draft_normalizer_version_requires_normalized_bytes() -> None:
    provenance = ContractDocumentProvenance(source_kind="upload")
    with pytest.raises(DomainValidationError, match="normalizer_version"):
        ContractRevisionDraft(
            project_id="proj",
            contract_id="api",
            original_bytes=b'{"openapi":"3.0.3"}',
            provenance=provenance,
            normalizer_version="normalizer.v2",
        )
    draft = ContractRevisionDraft(
        project_id="proj",
        contract_id="api",
        original_bytes=b'{"openapi":"3.0.3"}',
        provenance=provenance,
        normalized_bytes=b'{"openapi":"3.0.3"}',
        normalized_fingerprint="fp-1",
    )
    assert draft.normalizer_version == "normalizer.v1"


def test_draft_and_revision_reject_duplicate_referenced_paths() -> None:
    provenance = ContractDocumentProvenance(source_kind="upload")
    duplicates = (
        ReferencedContractDocument(relative_path="x.json", raw_bytes=b"1"),
        ReferencedContractDocument(relative_path="x.json", raw_bytes=b"2"),
    )
    with pytest.raises(DomainValidationError, match="duplicate referenced_documents path"):
        ContractRevisionDraft(
            project_id="proj",
            contract_id="api",
            original_bytes=b'{"openapi":"3.0.3"}',
            provenance=provenance,
            referenced_documents=duplicates,
        )
    document = make_document()
    with pytest.raises(DomainValidationError, match="duplicate referenced_documents path"):
        ContractRevision(
            revision_id="rev_1",
            workspace_id="ws",
            project_id="proj",
            contract_id="api",
            content_fingerprint=document.content_fingerprint,
            original_bytes=document.raw_bytes,
            provenance=document.provenance,
            created_at=datetime.now(UTC),
            referenced_documents=duplicates,
        )


def test_revision_rejects_mismatched_fingerprint() -> None:
    document = make_document()
    with pytest.raises(DomainValidationError, match="content_fingerprint"):
        ContractRevision(
            revision_id="rev_1",
            workspace_id="ws",
            project_id="proj",
            contract_id="api",
            content_fingerprint="not-the-hash",
            original_bytes=document.raw_bytes,
            provenance=document.provenance,
            created_at=datetime.now(UTC),
        )


def test_pair_selection_rejects_identical_ids() -> None:
    with pytest.raises(DomainValidationError, match="must differ"):
        ComparisonPairSelection(
            baseline_revision_id="rev_1",
            candidate_revision_id="rev_1",
            project_id="proj",
            contract_id="api",
        )


def test_unavailable_read_result_has_no_evidence() -> None:
    result = EvidenceReadResult(
        availability=EvidenceAvailability.UNAVAILABLE,
        comparison_profile_id="oasdiff@1.44.0+mapper.v1+opaque.v1+normalizer.v1+opaque_unreported.v1",
    )
    assert result.evidence is None


def test_incomplete_breaking_reads_as_unknown() -> None:
    evidence = ContractChangeEvidence(
        baseline_fingerprint="a",
        candidate_fingerprint="b",
        classification=CompatibilityClassification.BREAKING,
        change_status=ChangeStatus.CHANGED,
        completeness=Completeness.INCOMPLETE,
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
            ),
        ),
    )
    assert availability_for_evidence(evidence) is EvidenceAvailability.UNKNOWN
