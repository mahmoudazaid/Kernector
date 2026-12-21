"""Revision ingest, history, and pair-selection use cases (#737)."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.contract_change.access import TrustedWorkspaceAuthorizer
from application.contract_change.revisions import (
    GetContractRevision,
    GetContractRevisionRequest,
    GetContractRevisionSelection,
    GetContractRevisionSelectionRequest,
    IngestContractRevision,
    IngestContractRevisionRequest,
    ListContractRevisions,
    ListContractRevisionsRequest,
    SelectContractRevisionPair,
    SelectContractRevisionPairRequest,
)
from application.errors import ContractRevisionNotFoundError, InputRejectedError
from domain.auth.principal import Principal
from domain.contract_change.models import (
    ContractDocumentInput,
    NormalizationFailure,
    NormalizationFailureCode,
    NormalizationSuccess,
    fingerprint_contract_document,
)
from domain.project.access import ProjectAccessCaller
from infrastructure.contract_change.errors import ContractChangeStoreError
from infrastructure.contract_change.sql_revision_store import SqlContractRevisionStore
from test.domain.contract_change.conftest import make_document, make_spec

WS = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
WS_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
CALLER = ProjectAccessCaller(
    principal=Principal(user_id="usr_alice", username="alice"),
    workspace_id=WS,
)
RAW = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'
RAW_V2 = b'{"openapi":"3.0.3","info":{"title":"t","version":"2"},"paths":{}}'


class _Projects:
    def __init__(self, *project_ids: str) -> None:
        self._ids = set(project_ids)

    def exists(self, project_id: str) -> bool:
        return project_id in self._ids


class _Normalizer:
    def __init__(self, outcome: NormalizationSuccess | NormalizationFailure) -> None:
        self.outcome = outcome
        self.seen: list[ContractDocumentInput] = []

    def normalize(
        self, document: ContractDocumentInput
    ) -> NormalizationSuccess | NormalizationFailure:
        self.seen.append(document)
        return self.outcome


def _success(raw: bytes = RAW) -> NormalizationSuccess:
    return NormalizationSuccess(spec=make_spec(make_document(raw)))


def _failure(raw: bytes = RAW) -> NormalizationFailure:
    return NormalizationFailure(
        code=NormalizationFailureCode.PARSE_ERROR,
        message="invalid",
        input_fingerprint=fingerprint_contract_document(raw),
    )


def _ingest(
    tmp_path: Path,
    *,
    projects: _Projects | None = None,
    normalizer: _Normalizer | None = None,
) -> tuple[IngestContractRevision, SqlContractRevisionStore]:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS)
    use_case = IngestContractRevision(
        workspace_id=WS,
        revisions=store,
        normalizer=normalizer or _Normalizer(_success()),
        projects=projects or _Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    )
    return use_case, store


def _request(
    raw: bytes = RAW,
    *,
    project_id: str = "proj",
    contract_id: str = "api",
    source_id: str = "spec.json",
) -> IngestContractRevisionRequest:
    return IngestContractRevisionRequest(
        project_id=project_id,
        contract_id=contract_id,
        original_bytes=raw,
        source_type="upload",
        source_id=source_id,
        caller=CALLER,
        media_hint="json",
        declared_format="openapi_3_0",
        locator=source_id,
    )


def test_ingest_persists_after_successful_normalization(tmp_path: Path) -> None:
    use_case, store = _ingest(tmp_path)
    result = use_case.execute(_request())
    assert result.created is True
    loaded = store.get(result.revision.revision_id)
    assert loaded is not None
    assert loaded.original_bytes == RAW
    assert loaded.normalized_bytes is not None
    assert loaded.fidelity is not None
    assert loaded.normalizer_version == "normalizer.v1"
    assert loaded.provenance.source_reference is not None
    assert loaded.provenance.source_reference.source_id == "spec.json"


def test_normalization_failure_persists_nothing(tmp_path: Path) -> None:
    use_case, store = _ingest(tmp_path, normalizer=_Normalizer(_failure()))
    with pytest.raises(InputRejectedError):
        use_case.execute(_request())
    assert store.list_history(project_id="proj", contract_id="api") == ()


def test_missing_project_fails_closed(tmp_path: Path) -> None:
    use_case, store = _ingest(tmp_path, projects=_Projects())
    with pytest.raises(ContractRevisionNotFoundError, match="not found"):
        use_case.execute(_request())
    assert store.list_history(project_id="proj", contract_id="api") == ()


def test_idempotent_ingest_returns_existing_revision(tmp_path: Path) -> None:
    use_case, _store = _ingest(tmp_path)
    first = use_case.execute(_request(source_id="first.json"))
    again = use_case.execute(_request(source_id="second.json"))
    assert again.created is False
    assert again.revision.revision_id == first.revision.revision_id
    assert again.revision.provenance.source_reference is not None
    assert again.revision.provenance.source_reference.source_id == "first.json"


def test_list_and_get_revisions(tmp_path: Path) -> None:
    ingest, store = _ingest(tmp_path)
    first = ingest.execute(_request(RAW))
    second_normalizer = _Normalizer(_success(RAW_V2))
    ingest_v2 = IngestContractRevision(
        workspace_id=WS,
        revisions=store,
        normalizer=second_normalizer,
        projects=_Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    )
    second = ingest_v2.execute(_request(RAW_V2, source_id="v2.json"))
    listed = ListContractRevisions(
        workspace_id=WS,
        revisions=store,
        projects=_Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    ).execute(
        ListContractRevisionsRequest(
            project_id="proj", contract_id="api", caller=CALLER
        )
    )
    assert [item.revision_id for item in listed] == [
        first.revision.revision_id,
        second.revision.revision_id,
    ]
    loaded = GetContractRevision(
        workspace_id=WS,
        revisions=store,
        projects=_Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    ).execute(
        GetContractRevisionRequest(
            project_id="proj",
            contract_id="api",
            revision_id=first.revision.revision_id,
            caller=CALLER,
        )
    )
    assert loaded.revision_id == first.revision.revision_id


def test_missing_revision_fails_closed(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS)
    with pytest.raises(ContractRevisionNotFoundError, match="not found"):
        GetContractRevision(
            workspace_id=WS,
            revisions=store,
            projects=_Projects("proj"),
            authorizer=TrustedWorkspaceAuthorizer(WS),
        ).execute(
            GetContractRevisionRequest(
                project_id="proj",
                contract_id="api",
                revision_id="rev_missing",
                caller=CALLER,
            )
        )


def test_select_and_get_pair(tmp_path: Path) -> None:
    ingest, store = _ingest(tmp_path)
    baseline = ingest.execute(_request(RAW))
    ingest_v2 = IngestContractRevision(
        workspace_id=WS,
        revisions=store,
        normalizer=_Normalizer(_success(RAW_V2)),
        projects=_Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    )
    candidate = ingest_v2.execute(_request(RAW_V2, source_id="v2.json"))
    selected = SelectContractRevisionPair(
        workspace_id=WS,
        revisions=store,
        projects=_Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    ).execute(
        SelectContractRevisionPairRequest(
            project_id="proj",
            contract_id="api",
            baseline_revision_id=baseline.revision.revision_id,
            candidate_revision_id=candidate.revision.revision_id,
            caller=CALLER,
        )
    )
    loaded = GetContractRevisionSelection(
        workspace_id=WS,
        revisions=store,
        projects=_Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    ).execute(
        GetContractRevisionSelectionRequest(
            project_id="proj", contract_id="api", caller=CALLER
        )
    )
    assert loaded.baseline_revision_id == selected.baseline_revision_id
    assert loaded.candidate_revision_id == candidate.revision.revision_id


class _DenyAuthorizer:
    def permit(self, **_kwargs: object) -> bool:
        return False


def _shared(store: SqlContractRevisionStore) -> dict[str, object]:
    return {
        "workspace_id": WS,
        "revisions": store,
        "projects": _Projects("proj"),
        "authorizer": _DenyAuthorizer(),
    }


def test_select_pair_store_failure_is_not_input_rejected(tmp_path: Path) -> None:
    ingest, store = _ingest(tmp_path)
    baseline = ingest.execute(_request(RAW))
    ingest_v2 = IngestContractRevision(
        workspace_id=WS,
        revisions=store,
        normalizer=_Normalizer(_success(RAW_V2)),
        projects=_Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    )
    candidate = ingest_v2.execute(_request(RAW_V2, source_id="v2.json"))

    def boom(**_kwargs: object) -> None:
        raise ContractChangeStoreError("database is locked")

    store.select_pair = boom  # type: ignore[method-assign]
    with pytest.raises(ContractChangeStoreError, match="locked"):
        SelectContractRevisionPair(
            workspace_id=WS,
            revisions=store,
            projects=_Projects("proj"),
            authorizer=TrustedWorkspaceAuthorizer(WS),
        ).execute(
            SelectContractRevisionPairRequest(
                project_id="proj",
                contract_id="api",
                baseline_revision_id=baseline.revision.revision_id,
                candidate_revision_id=candidate.revision.revision_id,
                caller=CALLER,
            )
        )


def test_denying_authorizer_rejects_all_five_use_cases(tmp_path: Path) -> None:
    ingest, store = _ingest(tmp_path)
    stored = ingest.execute(_request(RAW))
    ingest_v2 = IngestContractRevision(
        workspace_id=WS,
        revisions=store,
        normalizer=_Normalizer(_success(RAW_V2)),
        projects=_Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    )
    candidate = ingest_v2.execute(_request(RAW_V2, source_id="v2.json"))
    SelectContractRevisionPair(
        workspace_id=WS,
        revisions=store,
        projects=_Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS),
    ).execute(
        SelectContractRevisionPairRequest(
            project_id="proj",
            contract_id="api",
            baseline_revision_id=stored.revision.revision_id,
            candidate_revision_id=candidate.revision.revision_id,
            caller=CALLER,
        )
    )
    denied = _shared(store)
    with pytest.raises(ContractRevisionNotFoundError, match="not found"):
        IngestContractRevision(
            normalizer=_Normalizer(_success(RAW_V2)),
            **denied,  # type: ignore[arg-type]
        ).execute(_request(RAW_V2, source_id="denied.json"))
    with pytest.raises(ContractRevisionNotFoundError, match="not found"):
        ListContractRevisions(**denied).execute(  # type: ignore[arg-type]
            ListContractRevisionsRequest(
                project_id="proj", contract_id="api", caller=CALLER
            )
        )
    with pytest.raises(ContractRevisionNotFoundError, match="not found"):
        GetContractRevision(**denied).execute(  # type: ignore[arg-type]
            GetContractRevisionRequest(
                project_id="proj",
                contract_id="api",
                revision_id=stored.revision.revision_id,
                caller=CALLER,
            )
        )
    with pytest.raises(ContractRevisionNotFoundError, match="not found"):
        SelectContractRevisionPair(**denied).execute(  # type: ignore[arg-type]
            SelectContractRevisionPairRequest(
                project_id="proj",
                contract_id="api",
                baseline_revision_id=stored.revision.revision_id,
                candidate_revision_id=candidate.revision.revision_id,
                caller=CALLER,
            )
        )
    with pytest.raises(ContractRevisionNotFoundError, match="not found"):
        GetContractRevisionSelection(**denied).execute(  # type: ignore[arg-type]
            GetContractRevisionSelectionRequest(
                project_id="proj", contract_id="api", caller=CALLER
            )
        )
    history = store.list_history(project_id="proj", contract_id="api")
    assert len(history) == 2
    selection = store.get_selection(project_id="proj", contract_id="api")
    assert selection is not None
    assert selection.baseline_revision_id == stored.revision.revision_id


def test_unset_selection_fails_closed(tmp_path: Path) -> None:
    store = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS)
    with pytest.raises(ContractRevisionNotFoundError, match="not found"):
        GetContractRevisionSelection(
            workspace_id=WS,
            revisions=store,
            projects=_Projects("proj"),
            authorizer=TrustedWorkspaceAuthorizer(WS),
        ).execute(
            GetContractRevisionSelectionRequest(
                project_id="proj", contract_id="api", caller=CALLER
            )
        )


def test_ingest_records_fingerprints_and_provenance(tmp_path: Path) -> None:
    use_case, _store = _ingest(tmp_path)
    result = use_case.execute(_request())
    revision = result.revision
    assert revision.workspace_id == WS
    assert revision.project_id == "proj"
    assert revision.contract_id == "api"
    assert revision.content_fingerprint == fingerprint_contract_document(RAW)
    assert revision.normalized_fingerprint is not None
    assert revision.created_at is not None
    assert revision.provenance.source_kind == "upload"
    assert revision.provenance.source_reference is not None
    assert revision.provenance.source_reference.source_type == "upload"
    assert revision.provenance.source_reference.source_id == "spec.json"


def test_cross_workspace_use_case_reads_fail_closed(tmp_path: Path) -> None:
    ingest, store_a = _ingest(tmp_path)
    stored = ingest.execute(_request())
    store_b = SqlContractRevisionStore(tmp_path / "cc.sqlite", WS_B)
    caller_b = ProjectAccessCaller(
        principal=Principal(user_id="usr_bob", username="bob"),
        workspace_id=WS_B,
    )
    listed = ListContractRevisions(
        workspace_id=WS_B,
        revisions=store_b,
        projects=_Projects("proj"),
        authorizer=TrustedWorkspaceAuthorizer(WS_B),
    ).execute(
        ListContractRevisionsRequest(
            project_id="proj", contract_id="api", caller=caller_b
        )
    )
    assert listed == ()
    with pytest.raises(ContractRevisionNotFoundError, match="not found"):
        GetContractRevision(
            workspace_id=WS_B,
            revisions=store_b,
            projects=_Projects("proj"),
            authorizer=TrustedWorkspaceAuthorizer(WS_B),
        ).execute(
            GetContractRevisionRequest(
                project_id="proj",
                contract_id="api",
                revision_id=stored.revision.revision_id,
                caller=caller_b,
            )
        )
    assert store_a.get(stored.revision.revision_id) is not None


def test_revision_ingest_does_not_require_oasdiff(tmp_path: Path) -> None:
    use_case, store = _ingest(tmp_path)
    result = use_case.execute(_request())
    assert store.get(result.revision.revision_id) is not None
