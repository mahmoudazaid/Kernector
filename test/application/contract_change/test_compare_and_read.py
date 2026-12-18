"""Compare+persist and explicit-profile reader use cases."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from application.contract_change.access import TrustedWorkspaceAuthorizer
from application.contract_change.compare import (
    CompareAndPersistContractChange,
    CompareContractChangeRequest,
)
from application.contract_change.read import (
    ReadContractChangeEvidence,
    ReadContractChangeRequest,
)
from application.errors import InputRejectedError
from domain.auth.principal import Principal
from domain.contract_change.errors import TransientComparisonError
from domain.contract_change.models import (
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    EvidenceAvailability,
    NormalizationSuccess,
)
from domain.contract_change.revisions import (
    ContractRevision,
    EvidenceReadResult,
    StoredChangeEvidence,
    availability_for_evidence,
)
from domain.project.access import ProjectAccessCaller
from infrastructure.contract_change.profile import PRODUCTION_PROFILE
from test.domain.contract_change.conftest import make_document, make_spec

WS = "ws-a"
CALLER = ProjectAccessCaller(
    principal=Principal(user_id="usr_alice", username="alice"),
    workspace_id=WS,
)
OTHER_CALLER = ProjectAccessCaller(
    principal=Principal(user_id="usr_bob", username="bob"),
    workspace_id="ws-other",
)


def _revision(revision_id: str, raw: bytes, *, project_id: str = "proj") -> ContractRevision:
    document = make_document(raw)
    return ContractRevision(
        revision_id=revision_id,
        workspace_id=WS,
        project_id=project_id,
        contract_id="api",
        content_fingerprint=document.content_fingerprint,
        original_bytes=document.raw_bytes,
        provenance=document.provenance,
        created_at=datetime.now(UTC),
    )


def _evidence() -> ContractChangeEvidence:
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
            ),
        ),
    )


class _Revisions:
    def __init__(self, rows: dict[str, ContractRevision]) -> None:
        self.rows = rows

    def get(self, revision_id: str) -> ContractRevision | None:
        return self.rows.get(revision_id)

    def attach_normalized(
        self,
        revision_id: str,
        *,
        normalized_bytes: bytes,
        normalized_fingerprint: str,
        normalizer_version: str = "normalizer.v1",
    ):
        return self.rows.get(revision_id)


class _Normalizer:
    def normalize(self, document):
        return NormalizationSuccess(make_spec(document))


class _Source:
    def __init__(self, *, boom: bool = False) -> None:
        self.calls = 0
        self.boom = boom

    def compare(self, *, baseline, candidate):
        self.calls += 1
        if self.boom:
            raise TransientComparisonError("docker missing")
        return _evidence()


class _Evidence:
    def __init__(self) -> None:
        self.rows: dict[tuple, StoredChangeEvidence] = {}
        self.writes = 0

    def get_durable(self, **kwargs):
        key = (
            kwargs["project_id"],
            kwargs["contract_id"],
            kwargs["baseline_revision_id"],
            kwargs["candidate_revision_id"],
            kwargs["comparison_profile_id"],
        )
        return self.rows.get(key)

    def persist_durable(self, **kwargs):
        self.writes += 1
        key = (
            kwargs["project_id"],
            kwargs["contract_id"],
            kwargs["baseline_revision_id"],
            kwargs["candidate_revision_id"],
            kwargs["comparison_profile_id"],
        )
        stored = StoredChangeEvidence(
            workspace_id=WS,
            project_id=kwargs["project_id"],
            contract_id=kwargs["contract_id"],
            baseline_revision_id=kwargs["baseline_revision_id"],
            candidate_revision_id=kwargs["candidate_revision_id"],
            comparison_profile_id=kwargs["comparison_profile_id"],
            schema_version=2,
            evidence=kwargs["evidence"],
        )
        self.rows[key] = stored
        return stored

    def get_comparison_evidence(self, **kwargs):
        stored = self.get_durable(**kwargs)
        if stored is None:
            return EvidenceReadResult(
                availability=EvidenceAvailability.UNAVAILABLE,
                comparison_profile_id=kwargs["comparison_profile_id"],
            )
        return EvidenceReadResult(
            availability=availability_for_evidence(stored.evidence),
            evidence=stored.evidence,
            comparison_profile_id=kwargs["comparison_profile_id"],
        )


def _use_case(revisions, source, evidence):
    return CompareAndPersistContractChange(
        workspace_id=WS,
        revisions=revisions,
        normalizer=_Normalizer(),
        source=source,
        evidence_store=evidence,
        authorizer=TrustedWorkspaceAuthorizer(WS),
        profile=PRODUCTION_PROFILE,
    )


def _request(**overrides: object) -> CompareContractChangeRequest:
    payload: dict[str, object] = {
        "project_id": "proj",
        "contract_id": "api",
        "baseline_revision_id": "rev_b",
        "candidate_revision_id": "rev_c",
        "comparison_profile_id": PRODUCTION_PROFILE.comparison_profile_id,
        "caller": CALLER,
    }
    payload.update(overrides)
    return CompareContractChangeRequest(**payload)  # type: ignore[arg-type]


def test_compare_persists_once_then_returns_cached_row() -> None:
    revisions = _Revisions(
        {
            "rev_b": _revision("rev_b", b'{"openapi":"3.0.3"}'),
            "rev_c": _revision("rev_c", b'{"openapi":"3.1.0"}'),
        }
    )
    source = _Source()
    evidence = _Evidence()
    use_case = _use_case(revisions, source, evidence)
    first = use_case.execute(_request())
    second = use_case.execute(_request())
    assert first.availability is EvidenceAvailability.AVAILABLE
    assert first.retryable is False
    assert second.evidence == first.evidence
    assert source.calls == 1
    assert evidence.writes == 1


def test_missing_revision_is_unavailable_without_compare() -> None:
    source = _Source()
    evidence = _Evidence()
    use_case = _use_case(_Revisions({}), source, evidence)
    result = use_case.execute(_request())
    assert result.availability is EvidenceAvailability.UNAVAILABLE
    assert result.retryable is False
    assert source.calls == 0
    assert evidence.writes == 0


def test_transient_compare_is_retryable_and_writes_nothing() -> None:
    revisions = _Revisions(
        {
            "rev_b": _revision("rev_b", b"a"),
            "rev_c": _revision("rev_c", b"b"),
        }
    )
    source = _Source(boom=True)
    evidence = _Evidence()
    use_case = _use_case(revisions, source, evidence)
    result = use_case.execute(_request())
    assert result.retryable is True
    assert result.availability is EvidenceAvailability.UNAVAILABLE
    assert evidence.writes == 0
    source.boom = False
    retry = use_case.execute(_request())
    assert source.calls == 2
    assert retry.retryable is False
    assert evidence.writes == 1
    assert retry.evidence is not None


def test_cross_project_revision_is_unavailable() -> None:
    revisions = _Revisions(
        {
            "rev_b": _revision("rev_b", b"a", project_id="other"),
            "rev_c": _revision("rev_c", b"b"),
        }
    )
    source = _Source()
    result = _use_case(revisions, source, _Evidence()).execute(_request())
    assert result.availability is EvidenceAvailability.UNAVAILABLE
    assert source.calls == 0


def test_reader_requires_profile_and_does_not_substitute() -> None:
    evidence = _Evidence()
    reader = ReadContractChangeEvidence(
        workspace_id=WS,
        reader=evidence,
        authorizer=TrustedWorkspaceAuthorizer(WS),
    )
    with pytest.raises(InputRejectedError):
        reader.execute(
            ReadContractChangeRequest(
                project_id="proj",
                contract_id="api",
                baseline_revision_id="rev_b",
                candidate_revision_id="rev_c",
                comparison_profile_id="  ",
                caller=CALLER,
            )
        )
    missing = reader.execute(
        ReadContractChangeRequest(
            project_id="proj",
            contract_id="api",
            baseline_revision_id="rev_b",
            candidate_revision_id="rev_c",
            comparison_profile_id="some-other-profile",
            caller=CALLER,
        )
    )
    assert missing.availability is EvidenceAvailability.UNAVAILABLE
    assert missing.evidence is None


def test_compare_denies_caller_from_another_workspace() -> None:
    revisions = _Revisions(
        {
            "rev_b": _revision("rev_b", b'{"openapi":"3.0.3"}'),
            "rev_c": _revision("rev_c", b'{"openapi":"3.1.0"}'),
        }
    )
    source = _Source()
    evidence = _Evidence()
    result = _use_case(revisions, source, evidence).execute(
        _request(caller=OTHER_CALLER)
    )
    assert result.availability is EvidenceAvailability.UNAVAILABLE
    assert result.evidence is None
    assert source.calls == 0
    assert evidence.writes == 0


def test_reader_denies_caller_from_another_workspace() -> None:
    evidence = _Evidence()
    evidence.persist_durable(
        project_id="proj",
        contract_id="api",
        baseline_revision_id="rev_b",
        candidate_revision_id="rev_c",
        comparison_profile_id=PRODUCTION_PROFILE.comparison_profile_id,
        evidence=_evidence(),
    )
    reader = ReadContractChangeEvidence(
        workspace_id=WS,
        reader=evidence,
        authorizer=TrustedWorkspaceAuthorizer(WS),
    )
    denied = reader.execute(
        ReadContractChangeRequest(
            project_id="proj",
            contract_id="api",
            baseline_revision_id="rev_b",
            candidate_revision_id="rev_c",
            comparison_profile_id=PRODUCTION_PROFILE.comparison_profile_id,
            caller=OTHER_CALLER,
        )
    )
    assert denied.availability is EvidenceAvailability.UNAVAILABLE
    assert denied.evidence is None
