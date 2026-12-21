"""#738 compare still works on revisions persisted by #737 ingest."""

from __future__ import annotations

from pathlib import Path

from application.contract_change.access import TrustedWorkspaceAuthorizer
from application.contract_change.compare import (
    CompareAndPersistContractChange,
    CompareContractChangeRequest,
)
from application.contract_change.revisions import (
    IngestContractRevision,
    IngestContractRevisionRequest,
)
from domain.auth.principal import Principal
from domain.contract_change.models import (
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    EvidenceAvailability,
)
from domain.project.access import ProjectAccessCaller
from infrastructure.contract_change.profile import PRODUCTION_PROFILE
from infrastructure.contract_change.spec_normalizer import OfflineSpecificationNormalizer
from infrastructure.contract_change.sql_evidence_store import SqlChangeEvidenceStore
from infrastructure.contract_change.sql_revision_store import SqlContractRevisionStore

WS = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CALLER = ProjectAccessCaller(
    principal=Principal(user_id="usr_alice", username="alice"),
    workspace_id=WS,
)
RAW = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'
RAW_V2 = b'{"openapi":"3.0.3","info":{"title":"t","version":"2"},"paths":{}}'


class _Projects:
    def exists(self, project_id: str) -> bool:
        return project_id == "proj"


class _Source:
    def compare(self, *, baseline, candidate):
        return ContractChangeEvidence(
            baseline_fingerprint=baseline.normalized_fingerprint,
            candidate_fingerprint=candidate.normalized_fingerprint,
            classification=CompatibilityClassification.NON_BREAKING,
            change_status=ChangeStatus.CHANGED,
            completeness=Completeness.COMPLETE,
            detector="oasdiff@1.44.0",
            engine_name="oasdiff",
            engine_version="1.44.0",
            changes=(
                ContractChangeItem(
                    change_id="info-contact",
                    location="info",
                    classification=CompatibilityClassification.NON_BREAKING,
                    severity="info",
                    summary="changed",
                    provenance="oasdiff:info-contact",
                ),
            ),
        )


def _ingest(path: Path, store: SqlContractRevisionStore) -> IngestContractRevision:
    return IngestContractRevision(
        workspace_id=WS,
        revisions=store,
        normalizer=OfflineSpecificationNormalizer(),
        projects=_Projects(),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    )


def _request(raw: bytes, source_id: str) -> IngestContractRevisionRequest:
    return IngestContractRevisionRequest(
        project_id="proj",
        contract_id="api",
        original_bytes=raw,
        source_type="upload",
        source_id=source_id,
        caller=CALLER,
        media_hint="json",
        declared_format="openapi_3_0",
        locator=source_id,
    )


def test_compare_loads_revisions_created_by_ingest_use_case(tmp_path: Path) -> None:
    path = tmp_path / "cc.sqlite"
    store = SqlContractRevisionStore(path, WS)
    ingest = _ingest(path, store)
    baseline = ingest.execute(_request(RAW, "v1.json")).revision
    candidate = ingest.execute(_request(RAW_V2, "v2.json")).revision
    result = CompareAndPersistContractChange(
        workspace_id=WS,
        revisions=store,
        normalizer=OfflineSpecificationNormalizer(),
        source=_Source(),
        evidence_store=SqlChangeEvidenceStore(path, WS),
        authorizer=TrustedWorkspaceAuthorizer(WS),
        profile=PRODUCTION_PROFILE,
    ).execute(
        CompareContractChangeRequest(
            project_id="proj",
            contract_id="api",
            baseline_revision_id=baseline.revision_id,
            candidate_revision_id=candidate.revision_id,
            comparison_profile_id=PRODUCTION_PROFILE.comparison_profile_id,
            caller=CALLER,
        )
    )
    assert result.availability is EvidenceAvailability.AVAILABLE
    assert result.evidence is not None
    assert result.retryable is False
