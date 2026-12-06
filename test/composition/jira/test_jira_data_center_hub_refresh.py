"""Hub OAuth refresh rotation across list/selection/sync/validate (#348 Slice E)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest

from application.errors import JiraDataCenterCredentialsRejectedError
from composition.errors import JiraConnectorError
from composition.jira.data_center_hub import (
    JiraDataCenterOAuthGrant,
    bound_hub_credential_store,
    complete_hub_oauth,
    hub_list_projects,
    hub_put_selection,
    hub_status,
    hub_sync,
    start_hub_oauth,
    submit_hub_pat,
    validate_hub_credential,
)
from infrastructure.config import (
    CredentialVaultSettings,
    JiraDataCenterOAuthSettings,
    load_settings,
)
from infrastructure.connectors.jira.data_center_oauth import (
    JiraDataCenterOAuthGrant as GatewayGrant,
    JiraDataCenterOAuthInvalidGrantError,
    JiraDataCenterOAuthTransportError,
)
from test.composition.jira.jira_fakes import (
    DC_BASE_URL,
    DC_TOKEN,
    FakeDataCenterClient,
    dc_settings,
    seed_workspace_edition,
)
from test.document_doubles import InMemoryDocumentCatalog
from test.doubles import InMemoryVectorStore

_WS_A = "ws_a"
_WS_B = "ws_b"
_USER = "usr_1"
_ACCESS_0 = "dc-oauth-access-0"
_ACCESS_1 = "dc-oauth-access-1"
_REFRESH_0 = "dc-oauth-refresh-0"
_REFRESH_1 = "dc-oauth-refresh-1"


def _crypto():
    from infrastructure.providers.secret_crypto import SecretCrypto

    return SecretCrypto(master_key=b"\x42" * 32, key_version=1)


def _oauth_settings(tmp_path: Path):
    base = dc_settings(load_settings(), tmp_path, token=None)
    catalog = replace(
        base.document_catalog,
        sql_path=tmp_path / "catalog.sqlite",
        workspace_id=_WS_A,
    )
    return replace(
        base,
        document_catalog=catalog,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32,
            key_version=1,
        ),
        jira_data_center=replace(
            base.jira_data_center,  # type: ignore[arg-type]
            oauth=JiraDataCenterOAuthSettings(
                client_id="dc-client",
                client_secret="dc-client-secret",
                redirect_uri="http://127.0.0.1:8000/api/v1/connectors/jira/oauth/callback",
            ),
        ),
    )


@dataclass
class FakeDcOAuthGateway:
    refresh_calls: list[str] = field(default_factory=list)
    refresh_results: list[object] = field(default_factory=list)
    on_refresh: object | None = None

    def refresh(self, refresh_token: str) -> GatewayGrant:
        self.refresh_calls.append(refresh_token)
        if self.on_refresh is not None:
            self.on_refresh(refresh_token)
        if self.refresh_results:
            result = self.refresh_results.pop(0)
            if isinstance(result, Exception):
                raise result
            assert isinstance(result, GatewayGrant)
            return result
        return GatewayGrant(
            access_token=_ACCESS_1,
            refresh_token=_REFRESH_1,
            expires_in=3600,
        )


@pytest.fixture
def settings(tmp_path: Path):
    return _oauth_settings(tmp_path)


@pytest.fixture(autouse=True)
def _no_real_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    def _refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("tests must inject a fake Data Center client")

    monkeypatch.setattr(
        "infrastructure.connectors.jira.data_center.HttpJiraDataCenterClient", _refuse
    )


def _seed_expired_oauth(settings, *, client: FakeDataCenterClient | None = None):
    fake = client or FakeDataCenterClient()
    start = start_hub_oauth(
        settings, user_id=_USER, workspace_id=_WS_A, crypto=_crypto()
    )
    complete_hub_oauth(
        settings,
        state=start.state,
        code="auth-code",
        user_id=_USER,
        workspace_id=_WS_A,
        connector_id=start.connector_id,
        grant=JiraDataCenterOAuthGrant(
            access_token=_ACCESS_0,
            refresh_token=_REFRESH_0,
            expires_in=-120,
            account_name="Ada",
        ),
        crypto=_crypto(),
        client_factory=fake.factory,
    )
    return fake


def test_list_projects_refreshes_expired_access_token(settings) -> None:
    client = _seed_expired_oauth(settings)
    gateway = FakeDcOAuthGateway()

    page = hub_list_projects(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        client_factory=client.factory,
        oauth_gateway=gateway,
    )

    assert [item.key for item in page.items] == ["ENG", "OPS"]
    assert gateway.refresh_calls == [_REFRESH_0]
    assert client.built[-1][1] == _ACCESS_1
    secrets = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    ).reveal()
    assert secrets is not None
    assert secrets.access_token == _ACCESS_1
    assert secrets.refresh_token == _REFRESH_1


def test_selection_validation_refreshes_expired_access_token(settings) -> None:
    client = _seed_expired_oauth(settings)
    gateway = FakeDcOAuthGateway()

    selection = hub_put_selection(
        settings,
        workspace_id=_WS_A,
        project_keys=["ENG"],
        crypto=_crypto(),
        client_factory=client.factory,
        oauth_gateway=gateway,
    )

    assert selection.project_keys == ("ENG",)
    assert gateway.refresh_calls == [_REFRESH_0]
    secrets = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    ).reveal()
    assert secrets is not None
    assert secrets.refresh_token == _REFRESH_1


def test_sync_refreshes_expired_access_token(
    settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from application.contracts import IngestRequest, IngestResponse
    from composition import container as composition_container

    class _RecordingIngest:
        def execute(self, request: IngestRequest) -> IngestResponse:
            return IngestResponse(
                accepted_ids=[document.source_id for document in request.documents],
                chunk_count=1,
                chunks_embedded=1,
                chunks_reused=0,
        )

    from domain.knowledge import ProcessingProfile

    ingest_kwargs: dict[str, object] = {}
    profile_kwargs: dict[str, object] = {}

    def _fake_ingest(_settings, **kwargs):
        ingest_kwargs.update(kwargs)
        return _RecordingIngest()

    def _fake_profile(_settings, **kwargs):
        profile_kwargs.update(kwargs)
        return ProcessingProfile(
            chunker_version="test",
            chunk_size=10,
            chunk_overlap=2,
            embedding_model="openrouter:test-embed",
        )

    monkeypatch.setattr(
        composition_container, "build_ingest_knowledge", _fake_ingest
    )
    monkeypatch.setattr(
        composition_container, "build_processing_profile", _fake_profile
    )
    client = _seed_expired_oauth(settings)
    hub_put_selection(
        settings,
        workspace_id=_WS_A,
        project_keys=["ENG"],
        crypto=_crypto(),
        client_factory=client.factory,
        oauth_gateway=FakeDcOAuthGateway(
            refresh_results=[
                GatewayGrant(
                    access_token=_ACCESS_1,
                    refresh_token=_REFRESH_1,
                    expires_in=3600,
                )
            ]
        ),
    )
    # Force expiry again after selection saved a fresh token.
    store = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    )
    store.mutate(
        lambda current: None
        if current is None
        else replace(
            current,
            access_token=_ACCESS_0,
            refresh_token=_REFRESH_0,
            access_token_expires_at=0.0,
        )
    )
    gateway = FakeDcOAuthGateway()

    result = hub_sync(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        client_factory=client.factory,
        oauth_gateway=gateway,
        catalog=InMemoryDocumentCatalog(),
        vector_store=InMemoryVectorStore(),
    )

    assert result.ingested_count >= 0
    assert gateway.refresh_calls == [_REFRESH_0]
    secrets = store.reveal()
    assert secrets is not None
    assert secrets.access_token == _ACCESS_1
    assert ingest_kwargs.get("workspace_id") == _WS_A
    assert profile_kwargs.get("workspace_id") == _WS_A


def test_sync_refreshes_once_after_rejected_search(
    settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from application.contracts import IngestRequest, IngestResponse
    from composition import container as composition_container
    from domain.errors import ConnectorAuthError
    from domain.knowledge import ProcessingProfile

    class _RecordingIngest:
        def execute(self, request: IngestRequest) -> IngestResponse:
            return IngestResponse(
                accepted_ids=[document.source_id for document in request.documents],
                chunk_count=1,
                chunks_embedded=1,
                chunks_reused=0,
        )

    monkeypatch.setattr(
        composition_container,
        "build_ingest_knowledge",
        lambda _settings, **_kwargs: _RecordingIngest(),
    )
    monkeypatch.setattr(
        composition_container,
        "build_processing_profile",
        lambda _settings, **_kwargs: ProcessingProfile(
            chunker_version="test",
            chunk_size=10,
            chunk_overlap=2,
            embedding_model="openrouter:test-embed",
        ),
    )

    class MidSyncClient(FakeDataCenterClient):
        def search_issues(self, jql, fields, page_size, next_page_token):
            if self._active_token == _ACCESS_0:
                raise ConnectorAuthError("expired mid-sync")
            return super().search_issues(jql, fields, page_size, next_page_token)

    client = MidSyncClient()
    start = start_hub_oauth(
        settings, user_id=_USER, workspace_id=_WS_A, crypto=_crypto()
    )
    complete_hub_oauth(
        settings,
        state=start.state,
        code="auth-code",
        user_id=_USER,
        workspace_id=_WS_A,
        connector_id=start.connector_id,
        grant=JiraDataCenterOAuthGrant(
            access_token=_ACCESS_0,
            refresh_token=_REFRESH_0,
            expires_in=3600,
            account_name="Ada",
        ),
        crypto=_crypto(),
        client_factory=FakeDataCenterClient().factory,
    )
    hub_put_selection(
        settings,
        workspace_id=_WS_A,
        project_keys=["ENG"],
        crypto=_crypto(),
        client_factory=client.factory,
        oauth_gateway=FakeDcOAuthGateway(),
    )
    store = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    )
    store.mutate(
        lambda current: None
        if current is None
        else replace(
            current,
            access_token=_ACCESS_0,
            refresh_token=_REFRESH_0,
            access_token_expires_at=4_000_000_000.0,
        )
    )
    gateway = FakeDcOAuthGateway()

    result = hub_sync(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        client_factory=client.factory,
        oauth_gateway=gateway,
        catalog=InMemoryDocumentCatalog(),
        vector_store=InMemoryVectorStore(),
    )

    assert result.ingested_count >= 0
    assert gateway.refresh_calls == [_REFRESH_0]
    secrets = store.reveal()
    assert secrets is not None
    assert secrets.access_token == _ACCESS_1
    assert secrets.refresh_token == _REFRESH_1
    status = hub_status(settings, workspace_id=_WS_A, crypto=_crypto())
    assert status.reauthorization_required is False


def test_validate_refreshes_expired_access_token(settings) -> None:
    client = _seed_expired_oauth(settings)
    gateway = FakeDcOAuthGateway()

    view = validate_hub_credential(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        client_factory=client.factory,
        oauth_gateway=gateway,
    )

    assert view.has_secret is True
    assert gateway.refresh_calls == [_REFRESH_0]


def test_auth_failure_refreshes_once_then_retries(settings) -> None:
    client = FakeDataCenterClient(rejected_tokens={_ACCESS_0})
    start = start_hub_oauth(
        settings, user_id=_USER, workspace_id=_WS_A, crypto=_crypto()
    )
    complete_hub_oauth(
        settings,
        state=start.state,
        code="auth-code",
        user_id=_USER,
        workspace_id=_WS_A,
        connector_id=start.connector_id,
        grant=JiraDataCenterOAuthGrant(
            access_token=_ACCESS_0,
            refresh_token=_REFRESH_0,
            expires_in=3600,
            account_name="Ada",
        ),
        crypto=_crypto(),
        client_factory=FakeDataCenterClient().factory,
    )
    gateway = FakeDcOAuthGateway()

    page = hub_list_projects(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        client_factory=client.factory,
        oauth_gateway=gateway,
    )

    assert [item.key for item in page.items] == ["ENG", "OPS"]
    assert gateway.refresh_calls == [_REFRESH_0]
    assert (_ACCESS_0, _ACCESS_1) == (
        client.built[0][1],
        client.built[-1][1],
    )


def test_concurrent_refresh_uses_rotated_pair(settings) -> None:
    client = _seed_expired_oauth(settings)
    store = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    )

    def _winner(_token: str) -> None:
        store.mutate(
            lambda current: None
            if current is None
            else replace(
                current,
                access_token="winner-access",
                refresh_token="winner-refresh",
                access_token_expires_at=4_000_000_000.0,
            )
        )

    gateway = FakeDcOAuthGateway(
        refresh_results=[
            GatewayGrant(
                access_token=_ACCESS_1,
                refresh_token=_REFRESH_1,
                expires_in=3600,
            )
        ],
        on_refresh=_winner,
    )

    hub_list_projects(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        client_factory=client.factory,
        oauth_gateway=gateway,
    )

    secrets = store.reveal()
    assert secrets is not None
    assert secrets.access_token == "winner-access"
    assert secrets.refresh_token == "winner-refresh"
    assert client.built[-1][1] == "winner-access"


def test_invalid_grant_keeps_concurrent_winner_tokens(settings) -> None:
    client = _seed_expired_oauth(settings)
    store = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    )

    def _winner(_token: str) -> None:
        store.mutate(
            lambda current: None
            if current is None
            else replace(
                current,
                access_token="winner-access",
                refresh_token="winner-refresh",
                access_token_expires_at=4_000_000_000.0,
                reauthorization_required=False,
            )
        )

    gateway = FakeDcOAuthGateway(
        refresh_results=[JiraDataCenterOAuthInvalidGrantError("already used")],
        on_refresh=_winner,
    )

    hub_list_projects(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        client_factory=client.factory,
        oauth_gateway=gateway,
    )

    secrets = store.reveal()
    assert secrets is not None
    assert secrets.access_token == "winner-access"
    assert secrets.refresh_token == "winner-refresh"
    status = hub_status(settings, workspace_id=_WS_A, crypto=_crypto())
    assert status.reauthorization_required is False
    assert client.built[-1][1] == "winner-access"


def test_invalid_grant_marks_only_that_workspace(settings) -> None:
    client = _seed_expired_oauth(settings)
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id=_WS_B,
        base_url=DC_BASE_URL,
        url_provenance="hub_admin",
    )
    submit_hub_pat(
        settings,
        workspace_id=_WS_B,
        pat="pat-b",
        crypto=_crypto(),
        client_factory=FakeDataCenterClient().factory,
    )
    gateway = FakeDcOAuthGateway(
        refresh_results=[JiraDataCenterOAuthInvalidGrantError("bad")]
    )

    with pytest.raises(JiraDataCenterCredentialsRejectedError):
        hub_list_projects(
            settings,
            workspace_id=_WS_A,
            crypto=_crypto(),
            client_factory=client.factory,
            oauth_gateway=gateway,
        )

    status_a = hub_status(settings, workspace_id=_WS_A, crypto=_crypto())
    status_b = hub_status(settings, workspace_id=_WS_B, crypto=_crypto())
    assert status_a.reauthorization_required is True
    assert status_b.reauthorization_required is False
    assert status_b.connected is True
    secrets = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    ).reveal()
    assert secrets is None or (
        secrets.access_token is None and secrets.refresh_token is None
    )


def test_transient_refresh_failure_keeps_credential(settings) -> None:
    client = _seed_expired_oauth(settings)
    gateway = FakeDcOAuthGateway(
        refresh_results=[JiraDataCenterOAuthTransportError("down")]
    )

    with pytest.raises(JiraConnectorError):
        hub_list_projects(
            settings,
            workspace_id=_WS_A,
            crypto=_crypto(),
            client_factory=client.factory,
            oauth_gateway=gateway,
        )

    secrets = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    ).reveal()
    assert secrets is not None
    assert secrets.refresh_token == _REFRESH_0
    assert secrets.access_token == _ACCESS_0
    status = hub_status(settings, workspace_id=_WS_A, crypto=_crypto())
    assert status.reauthorization_required is False


def test_oauth_refresh_never_falls_back_to_pat_or_env_token(settings) -> None:
    settings_with_env = replace(
        settings,
        jira_data_center=replace(
            settings.jira_data_center,  # type: ignore[arg-type]
            token=DC_TOKEN,
        ),
    )
    client = _seed_expired_oauth(settings_with_env)
    gateway = FakeDcOAuthGateway(
        refresh_results=[JiraDataCenterOAuthInvalidGrantError("bad")]
    )

    with pytest.raises(JiraDataCenterCredentialsRejectedError):
        hub_list_projects(
            settings_with_env,
            workspace_id=_WS_A,
            crypto=_crypto(),
            client_factory=client.factory,
            oauth_gateway=gateway,
        )

    assert DC_TOKEN not in {token for _, token in client.built}
    assert all(token != DC_TOKEN for _, token in client.built)
