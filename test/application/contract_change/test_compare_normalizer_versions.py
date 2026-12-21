"""A later normalizer profile can compare revisions already attached under v1."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from application.contract_change.access import TrustedWorkspaceAuthorizer
from application.contract_change.compare import (
    CompareAndPersistContractChange,
    CompareContractChangeRequest,
)
from domain.auth.principal import Principal
from domain.contract_change.models import (
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    EvidenceAvailability,
    NormalizationSuccess,
)
from domain.contract_change.revisions import ContractRevisionDraft
from domain.project.access import ProjectAccessCaller
from infrastructure.contract_change.profile import PRODUCTION_PROFILE
from infrastructure.contract_change.sql_evidence_store import SqlChangeEvidenceStore
from infrastructure.contract_change.sql_revision_store import SqlContractRevisionStore
from test.domain.contract_change.conftest import make_document, make_spec

WS = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CALLER = ProjectAccessCaller(
    principal=Principal(user_id="usr_alice", username="alice"),
    workspace_id=WS,
)


class _Normalizer:
    def __init__(self, suffix: bytes) -> None:
        self.suffix = suffix

    def normalize(self, document):
        spec = make_spec(document)
        return NormalizationSuccess(
            replace(
                spec,
                normalized_bytes=spec.normalized_bytes + self.suffix,
                normalized_fingerprint=spec.normalized_fingerprint + self.suffix.decode(),
            )
        )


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
                    change_id="api-path-removed-without-deprecation",
                    location="GET /items",
                    classification=CompatibilityClassification.NON_BREAKING,
                    severity="info",
                    summary="changed",
                    provenance="oasdiff:api-path-removed-without-deprecation",
                ),
            ),
        )


def test_compare_same_revisions_under_two_normalizer_versions(tmp_path: Path) -> None:
    path = tmp_path / "cc.sqlite"
    revisions = SqlContractRevisionStore(path, WS)
    evidence = SqlChangeEvidenceStore(path, WS)
    raw_base = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'
    raw_cand = b'{"openapi":"3.0.3","info":{"title":"t","version":"2"},"paths":{}}'
    baseline = revisions.ingest(
        ContractRevisionDraft(
            project_id="proj",
            contract_id="api",
            original_bytes=raw_base,
            provenance=make_document(raw_base).provenance,
        )
    )
    candidate = revisions.ingest(
        ContractRevisionDraft(
            project_id="proj",
            contract_id="api",
            original_bytes=raw_cand,
            provenance=make_document(raw_cand).provenance,
        )
    )
    first = CompareAndPersistContractChange(
        workspace_id=WS,
        revisions=revisions,
        normalizer=_Normalizer(b""),
        source=_Source(),
        evidence_store=evidence,
        authorizer=TrustedWorkspaceAuthorizer(WS),
        profile=PRODUCTION_PROFILE,
    )
    first_result = first.execute(
        CompareContractChangeRequest(
            project_id="proj",
            contract_id="api",
            baseline_revision_id=baseline.revision_id,
            candidate_revision_id=candidate.revision_id,
            comparison_profile_id=PRODUCTION_PROFILE.comparison_profile_id,
            caller=CALLER,
        )
    )
    assert first_result.availability is EvidenceAvailability.AVAILABLE
    profile_v2 = replace(
        PRODUCTION_PROFILE,
        comparison_profile_id=PRODUCTION_PROFILE.comparison_profile_id.replace(
            "normalizer.v1", "normalizer.v2"
        ),
        normalizer_version="normalizer.v2",
    )
    second = CompareAndPersistContractChange(
        workspace_id=WS,
        revisions=revisions,
        normalizer=_Normalizer(b"\n"),
        source=_Source(),
        evidence_store=evidence,
        authorizer=TrustedWorkspaceAuthorizer(WS),
        profile=profile_v2,
    )
    second_result = second.execute(
        CompareContractChangeRequest(
            project_id="proj",
            contract_id="api",
            baseline_revision_id=baseline.revision_id,
            candidate_revision_id=candidate.revision_id,
            comparison_profile_id=profile_v2.comparison_profile_id,
            caller=CALLER,
        )
    )
    assert second_result.availability is EvidenceAvailability.AVAILABLE
    assert second_result.evidence is not None
    stored = revisions.get(baseline.revision_id)
    assert stored is not None
    assert stored.normalized_bytes == raw_base
