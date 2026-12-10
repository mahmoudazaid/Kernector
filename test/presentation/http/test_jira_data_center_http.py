"""Jira Data Center Hub over HTTP with real composition and a mocked Jira transport."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from application.contracts import IngestRequest, IngestResponse
from composition import container as composition_container
from domain.auth.authorization import RoleAssignments
from domain.auth.permissions import DEFAULT_PERMISSION_SCHEME
from domain.auth.principal import Principal
from domain.jira.data_center_credentials import JiraDataCenterCredential
from domain.jira.workspace_config import WorkspaceJiraConfig
from domain.project.access import ProjectAccessCaller
from infrastructure.config import CredentialVaultSettings, load_settings
from infrastructure.connectors.jira import data_center
from infrastructure.connectors.jira.data_center import configured_instance_id
from infrastructure.connectors.jira.sql_data_center_credentials import (
    SqlJiraDataCenterCredentialStore,
)
from infrastructure.connectors.jira.sql_workspace_config import (
    SqlWorkspaceJiraConfigStore,
)
from infrastructure.providers.secret_crypto import SecretCrypto
from presentation.http import deps
from presentation.http.app import create_app
from test.composition.jira.jira_fakes import dc_settings, seed_workspace_edition
from test.document_doubles import InMemoryDocumentCatalog
from test.doubles import InMemoryVectorStore


def _admin_assignments_for(_settings, caller: ProjectAccessCaller) -> RoleAssignments:
    """Hub HTTP tests exercise connector flows, not RBAC denial paths."""
    return RoleAssignments(
        workspace_roles={caller.workspace_id: "workspace_admin"},
        workspace_schemes={caller.workspace_id: DEFAULT_PERMISSION_SCHEME},
    )

BASE = "/api/v1/connectors/jira"
TOKEN = "dc-e2e-personal-access-token-7f3a9b"
JIRA_URL = "https://jira.example.com/jira"
HTTP_WORKSPACE_ID = "test-workspace"


class FakeJiraServer:
    def __init__(self) -> None:
        self.reject = False
        self.fail = False
        self.myself_status: int | None = None
        self.myself_headers: dict[str, str] = {}
        self.myself_text: str | None = None
        self.myself_json: object | None = None
        self.seen_auth: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen_auth.add(request.headers.get("authorization", ""))
        if self.reject:
            return httpx.Response(401, text=f"bad token {TOKEN}")
        if self.fail:
            return httpx.Response(500, text=f"stack trace with {TOKEN}")
        path = request.url.path.removeprefix("/jira/rest/api/2")
        if path == "/myself":
            if self.myself_status is not None:
                if self.myself_text is not None:
                    return httpx.Response(
                        self.myself_status,
                        headers=self.myself_headers,
                        text=self.myself_text,
                    )
                if self.myself_json is not None:
                    return httpx.Response(
                        self.myself_status,
                        headers=self.myself_headers,
                        json=self.myself_json,
                    )
                return httpx.Response(
                    self.myself_status, headers=self.myself_headers
                )
            return httpx.Response(
                200, json={"displayName": "Ada Lovelace", "name": "ada"}
            )
        if path == "/serverInfo":
            return httpx.Response(
                200, json={"serverId": "SRV-E2E", "serverTitle": "Example Jira"}
            )
        if path == "/project":
            return httpx.Response(200, json=[{"key": "ENG", "name": "Engineering"}])
        if path == "/project/ENG":
            return httpx.Response(200, json={"key": "ENG", "name": "Engineering"})
        if path == "/search":
            return httpx.Response(
                200,
                json={
                    "startAt": 0,
                    "maxResults": 50,
                    "total": 1,
                    "issues": [
                        {
                            "id": "1",
                            "key": "ENG-1",
                            "fields": {
                                "summary": "Login",
                                "updated": "2026-09-01T10:00:00.000+0000",
                                "description": "h2. Steps\n* open",
                            },
                        }
                    ],
                },
            )
        return httpx.Response(404)


class RecordingIngest:
    publishes_vectors = False

    def __init__(self) -> None:
        self.requests: list[IngestRequest] = []

    def execute(self, request: IngestRequest) -> IngestResponse:
        self.requests.append(request)
        return IngestResponse(
            accepted_ids=[document.source_id for document in request.documents],
            chunk_count=1,
            chunks_embedded=1,
            chunks_reused=0,
        )


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = replace(
        dc_settings(load_settings(), tmp_path, base_url=JIRA_URL, token=None),
        workspace_ai_env_fallback=True,
        workspace_ai_env_fallback_workspace_id=HTTP_WORKSPACE_ID,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32,
            key_version=1,
        ),
        document_catalog=replace(
            load_settings().document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id=HTTP_WORKSPACE_ID,
        ),
    )
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id=HTTP_WORKSPACE_ID,
        base_url=JIRA_URL,
        url_provenance="hub_admin",
    )
    server = FakeJiraServer()
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    ingest = RecordingIngest()
    real_client = data_center.HttpJiraDataCenterClient
    monkeypatch.setattr(
        data_center,
        "HttpJiraDataCenterClient",
        lambda base_url, token: real_client(
            base_url, token, transport=httpx.MockTransport(server)
        ),
    )
    monkeypatch.setattr(deps, "get_document_catalog", lambda: catalog)
    monkeypatch.setattr(deps, "get_document_catalog_for", lambda _ws: catalog)
    monkeypatch.setattr(deps, "get_vector_store", lambda: store)
    monkeypatch.setattr(deps, "get_vector_store_for", lambda _ws: store)
    from domain.knowledge import ProcessingProfile

    monkeypatch.setattr(deps, "_role_assignments_for", _admin_assignments_for)
    monkeypatch.setattr(
        composition_container,
        "build_ingest_knowledge",
        lambda _settings, **_kwargs: ingest,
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
    app = create_app()
    app.dependency_overrides[deps.get_settings] = lambda: settings
    app.dependency_overrides[deps.get_trusted_caller] = lambda: ProjectAccessCaller(
        principal=Principal(user_id="usr_test", username="test"),
        workspace_id=HTTP_WORKSPACE_ID,
    )
    client = TestClient(app, follow_redirects=False)
    return settings, server, catalog, ingest, client


def test_data_center_hub_flow_never_exposes_the_token(world) -> None:
    settings, server, catalog, ingest, client = world
    responses = []

    responses.append(status := client.get(BASE))
    body = status.json()
    assert body["edition"] == "data_center"
    assert body["connection_state"] == "setup_required"
    assert body["pat_connect_available"] is True
    assert body["oauth_ready"] is True
    assert body["connected"] is False

    responses.append(connect := client.post(f"{BASE}/pat", json={"pat": TOKEN}))
    assert connect.status_code == 200
    assert connect.json()["connected"] is True
    assert connect.json()["account_name"] == "Ada Lovelace"
    assert TOKEN not in connect.text

    responses.append(projects := client.get(f"{BASE}/projects"))
    assert projects.json()["items"] == [{"key": "ENG", "name": "Engineering"}]
    responses.append(
        selection := client.put(f"{BASE}/selection", json={"project_keys": ["ENG"]})
    )
    assert selection.json()["site"]["instance_id"] == "SRV-E2E"
    assert selection.json()["site"]["cloud_id"] == "SRV-E2E"
    responses.append(client.get(f"{BASE}/selection"))
    responses.append(sync := client.post(f"{BASE}/sync"))
    assert sync.json()["ingested_count"] == 1
    responses.append(ready := client.get(BASE))
    assert ready.json()["connection_state"] == "ready"
    assert ready.json()["document_count"] == 1
    responses.append(client.get(f"{BASE}/last-sync"))

    server.fail = True
    responses.append(failed := client.post(f"{BASE}/sync"))
    assert failed.status_code == 502
    responses.append(failed_projects := client.get(f"{BASE}/projects"))
    assert failed_projects.status_code == 502

    server.fail, server.reject = False, True
    responses.append(rejected := client.get(f"{BASE}/projects"))
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "jira_reauthorization_required"
    responses.append(after := client.get(BASE))
    assert after.json()["connection_state"] == "reauthorization_required"

    server.reject = False
    responses.append(recovered := client.post(f"{BASE}/pat", json={"pat": TOKEN}))
    assert recovered.status_code == 200
    assert recovered.json()["connection_state"] == "ready"
    assert recovered.json()["project_keys"] == ["ENG"]

    assert server.seen_auth == {f"Bearer {TOKEN}"}
    for response in responses:
        assert TOKEN not in response.text
        assert TOKEN not in json.dumps(dict(response.headers))
    assert TOKEN not in repr(list(catalog.all()))
    assert ingest.requests
    assert TOKEN not in repr(ingest.requests)
    assert TOKEN not in repr(settings)

    removed = client.delete(BASE)
    assert removed.status_code == 204
    assert list(catalog.all()) == []
    assert client.get(BASE).json()["connected"] is False


def test_hub_routes_are_workspace_isolated(world) -> None:
    """Workspace A Hub grant is invisible to workspace B."""
    _settings, _server, _catalog, _ingest, client = world
    assert client.post(f"{BASE}/pat", json={"pat": TOKEN}).status_code == 200
    assert client.get(BASE).json()["connected"] is True

    app = client.app
    app.dependency_overrides[deps.get_trusted_caller] = lambda: ProjectAccessCaller(
        principal=Principal(user_id="usr_other", username="other"),
        workspace_id="ws_foreign",
    )
    foreign = client.get(BASE).json()
    assert foreign["connected"] is False
    # Foreign workspace has no Hub edition row → fail-closed, not A's DC Hub grant.
    assert foreign["connection_state"] == "not_configured"
    assert foreign.get("edition") in (None,)
    projects = client.get(f"{BASE}/projects")
    assert projects.status_code == 409
    assert projects.json()["code"] == "jira_edition_not_selected"


def test_cloud_only_site_routes_are_409_in_data_center_mode(world) -> None:
    _settings, _server, _catalog, _ingest, client = world

    for response in (
        client.get(f"{BASE}/sites"),
        client.put(f"{BASE}/site", json={"cloud_id": "cloud-acme"}),
    ):
        assert response.status_code == 409
        assert response.json()["code"] == "jira_data_center_mode"

    # Deployment DC OAuth app is seeded: start returns the authorize URL (not 409).
    oauth = client.get(f"{BASE}/oauth/start")
    assert oauth.status_code == 302
    assert "authorize" in oauth.headers["location"]
    assert "jira=unconfigured" not in oauth.headers["location"]


def test_unconfigured_data_center_requires_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = replace(
        dc_settings(load_settings(), tmp_path, base_url=JIRA_URL, token=None),
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32,
            key_version=1,
        ),
        document_catalog=replace(
            load_settings().document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id=HTTP_WORKSPACE_ID,
        ),
    )
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id=HTTP_WORKSPACE_ID,
        base_url=JIRA_URL,
        url_provenance="hub_admin",
    )
    monkeypatch.setattr(deps, "get_document_catalog", InMemoryDocumentCatalog)
    monkeypatch.setattr(
        deps, "get_document_catalog_for", lambda _ws: InMemoryDocumentCatalog()
    )
    monkeypatch.setattr(deps, "_role_assignments_for", _admin_assignments_for)
    app = create_app()
    app.dependency_overrides[deps.get_settings] = lambda: settings
    app.dependency_overrides[deps.get_trusted_caller] = lambda: ProjectAccessCaller(
        principal=Principal(user_id="usr_test", username="test"),
        workspace_id=HTTP_WORKSPACE_ID,
    )
    client = TestClient(app)

    status = client.get(BASE).json()
    projects = client.get(f"{BASE}/projects")

    assert status["edition"] == "data_center"
    assert status["connected"] is False
    assert status["setup_required"] is True
    assert status["pat_connect_available"] is True
    assert projects.status_code == 409
    assert projects.json()["code"] in {
        "jira_setup_required",
        "jira_reauthorization_required",
        "jira_not_connected",
    }


def test_cloud_pat_endpoint_is_409(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = replace(
        load_settings(),
        jira_data_center=None,
        document_catalog=replace(
            load_settings().document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id=HTTP_WORKSPACE_ID,
        ),
    )
    seed_workspace_edition(
        settings, edition="cloud", workspace_id=HTTP_WORKSPACE_ID
    )
    monkeypatch.setattr(deps, "_role_assignments_for", _admin_assignments_for)
    app = create_app()
    app.dependency_overrides[deps.get_settings] = lambda: settings
    app.dependency_overrides[deps.get_trusted_caller] = lambda: ProjectAccessCaller(
        principal=Principal(user_id="usr_test", username="test"),
        workspace_id=HTTP_WORKSPACE_ID,
    )
    client = TestClient(app)
    response = client.post(f"{BASE}/pat", json={"pat": TOKEN})
    assert response.status_code == 409
    assert response.json()["code"] == "jira_data_center_mode"


def test_pat_connect_works_without_env_jira_dc_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hub PAT uses persisted workspace URL; env JIRA_DC_* is not required (#567)."""
    settings = replace(
        load_settings(),
        jira_data_center=None,
        workspace_ai_env_fallback=True,
        workspace_ai_env_fallback_workspace_id=HTTP_WORKSPACE_ID,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32,
            key_version=1,
        ),
        document_catalog=replace(
            load_settings().document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id=HTTP_WORKSPACE_ID,
        ),
    )
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id=HTTP_WORKSPACE_ID,
        base_url=JIRA_URL,
        url_provenance="hub_admin",
    )
    server = FakeJiraServer()
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    real_client = data_center.HttpJiraDataCenterClient
    monkeypatch.setattr(
        data_center,
        "HttpJiraDataCenterClient",
        lambda base_url, token: real_client(
            base_url, token, transport=httpx.MockTransport(server)
        ),
    )
    monkeypatch.setattr(deps, "get_document_catalog", lambda: catalog)
    monkeypatch.setattr(deps, "get_document_catalog_for", lambda _ws: catalog)
    monkeypatch.setattr(deps, "get_vector_store", lambda: store)
    monkeypatch.setattr(deps, "get_vector_store_for", lambda _ws: store)
    monkeypatch.setattr(deps, "_role_assignments_for", _admin_assignments_for)
    app = create_app()
    app.dependency_overrides[deps.get_settings] = lambda: settings
    app.dependency_overrides[deps.get_trusted_caller] = lambda: ProjectAccessCaller(
        principal=Principal(user_id="usr_test", username="test"),
        workspace_id=HTTP_WORKSPACE_ID,
    )
    client = TestClient(app)

    status = client.get(BASE).json()
    assert status["edition"] == "data_center"
    assert status["pat_connect_available"] is True

    connect = client.post(f"{BASE}/pat", json={"pat": TOKEN})
    assert connect.status_code == 200
    assert connect.json()["connected"] is True
    assert connect.json()["account_name"] == "Ada Lovelace"
    assert TOKEN not in connect.text


_TEST_VAULT = CredentialVaultSettings(master_key=b"\x42" * 32, key_version=1)
_NO_VAULT = CredentialVaultSettings(master_key=None, key_version=None)


def _hub_client_without_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    server: FakeJiraServer | None = None,
    credential_vault: CredentialVaultSettings = _TEST_VAULT,
) -> tuple[TestClient, FakeJiraServer]:
    """Build a Hub TestClient with ``jira_data_center=None`` (no JIRA_DC_*)."""
    settings = replace(
        load_settings(),
        jira_data_center=None,
        workspace_ai_env_fallback=True,
        workspace_ai_env_fallback_workspace_id=HTTP_WORKSPACE_ID,
        credential_vault=credential_vault,
        document_catalog=replace(
            load_settings().document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id=HTTP_WORKSPACE_ID,
        ),
    )
    fake = server or FakeJiraServer()
    catalog = InMemoryDocumentCatalog()
    store = InMemoryVectorStore()
    real_client = data_center.HttpJiraDataCenterClient
    monkeypatch.setattr(
        data_center,
        "HttpJiraDataCenterClient",
        lambda base_url, token: real_client(
            base_url, token, transport=httpx.MockTransport(fake)
        ),
    )
    monkeypatch.setattr(deps, "get_document_catalog", lambda: catalog)
    monkeypatch.setattr(deps, "get_document_catalog_for", lambda _ws: catalog)
    monkeypatch.setattr(deps, "get_vector_store", lambda: store)
    monkeypatch.setattr(deps, "get_vector_store_for", lambda _ws: store)
    monkeypatch.setattr(deps, "_role_assignments_for", _admin_assignments_for)
    app = create_app()
    app.dependency_overrides[deps.get_settings] = lambda: settings
    app.dependency_overrides[deps.get_trusted_caller] = lambda: ProjectAccessCaller(
        principal=Principal(user_id="usr_test", username="test"),
        workspace_id=HTTP_WORKSPACE_ID,
    )
    return TestClient(app), fake


def test_admin_put_configuration_then_pat_without_env_jira_dc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Workspace admin configures DC URL via Hub API when env vars are absent."""
    client, _server = _hub_client_without_env(tmp_path, monkeypatch)

    status = client.get(BASE).json()
    assert status["connection_state"] == "not_configured"
    assert status["edition"] is None

    saved = client.put(
        f"{BASE}/configuration",
        json={
            "edition": "data_center",
            "base_url": JIRA_URL,
            "expected_version": 0,
        },
    )
    assert saved.status_code == 200
    body = saved.json()
    assert body["edition"] == "data_center"
    assert body["base_url"] == JIRA_URL
    assert body["url_provenance"] == "hub_admin"

    connect = client.post(f"{BASE}/pat", json={"pat": TOKEN})
    assert connect.status_code == 200
    payload = connect.json()
    assert payload["connected"] is True
    assert payload["edition"] == "data_center"
    assert payload["account_name"] == "Ada Lovelace"
    assert TOKEN not in connect.text
    assert TOKEN not in json.dumps(payload)


def test_cloud_configuration_put_works_without_credential_vault_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The vault key is optional; the disconnect probe must not require it."""
    client, _ = _hub_client_without_env(
        tmp_path, monkeypatch, credential_vault=_NO_VAULT
    )

    saved = client.put(
        f"{BASE}/configuration",
        json={"edition": "cloud", "expected_version": 0},
    )

    assert saved.status_code == 200, saved.text
    assert saved.json()["edition"] == "cloud"
    assert saved.json()["version"] == 1


def test_disconnect_required_fails_closed_without_credential_vault_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored DC credential still blocks an edition switch with no vault key."""
    client, _ = _hub_client_without_env(
        tmp_path, monkeypatch, credential_vault=_NO_VAULT
    )
    saved = client.put(
        f"{BASE}/configuration",
        json={
            "edition": "data_center",
            "base_url": JIRA_URL,
            "expected_version": 0,
        },
    )
    assert saved.status_code == 200, saved.text
    SqlJiraDataCenterCredentialStore(
        tmp_path / "catalog.sqlite",
        crypto=SecretCrypto(master_key=b"\x42" * 32, key_version=1),
    ).save(
        HTTP_WORKSPACE_ID,
        JiraDataCenterCredential(
            credential_type="pat",
            configured_instance_id="url-aaaaaaaaaaaaaaaa",
            connector_id="jira_dc_conn_1",
            access_token=None,
            refresh_token=None,
            pat=TOKEN,
            access_token_expires_at=None,
            account_name="Ada",
            site=None,
            project_keys=(),
            last_synced_at=None,
            last_sync_new=None,
            last_sync_updated=None,
            last_sync_unchanged=None,
            last_sync_removed=None,
            last_sync_failed=None,
            reauthorization_required=False,
        ),
    )

    switched = client.put(
        f"{BASE}/configuration",
        json={"edition": "cloud", "expected_version": saved.json()["version"]},
    )

    assert switched.status_code == 409, switched.text
    assert switched.json()["code"] == "jira_disconnect_required"
    assert TOKEN not in switched.text


def test_pat_rejected_without_env_returns_safe_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = FakeJiraServer()
    server.reject = True
    client, _ = _hub_client_without_env(tmp_path, monkeypatch, server=server)
    client.put(
        f"{BASE}/configuration",
        json={
            "edition": "data_center",
            "base_url": JIRA_URL,
            "expected_version": 0,
        },
    )
    response = client.post(f"{BASE}/pat", json={"pat": TOKEN})
    assert response.status_code in {401, 409, 502}
    assert TOKEN not in response.text
    detail = response.json()
    assert TOKEN not in json.dumps(detail)


def test_configuration_rejects_non_https_base_url_without_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = _hub_client_without_env(tmp_path, monkeypatch)
    response = client.put(
        f"{BASE}/configuration",
        json={
            "edition": "data_center",
            "base_url": "http://jira.example.com",
            "expected_version": 0,
        },
    )
    assert response.status_code == 422
    assert "http://jira.example.com" not in response.text or "https" in response.text.lower()


def test_grandfathered_http_configuration_put_then_pat_connect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Legacy http rows stay connected for Disconnect; Hub writes/connect need HTTPS."""
    http_url = "http://jira.internal.example:8080/jira"
    https_url = "https://jira.internal.example/jira"
    client, _ = _hub_client_without_env(tmp_path, monkeypatch)
    seeded = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite").save(
        WorkspaceJiraConfig(
            workspace_id=HTTP_WORKSPACE_ID,
            edition="data_center",
            base_url=http_url,
            url_provenance="legacy_http_grandfathered",
            version=0,
        ),
        expected_version=0,
    )
    SqlJiraDataCenterCredentialStore(
        tmp_path / "catalog.sqlite",
        crypto=SecretCrypto(master_key=b"\x42" * 32, key_version=1),
    ).save(
        HTTP_WORKSPACE_ID,
        JiraDataCenterCredential(
            credential_type="pat",
            configured_instance_id=configured_instance_id(http_url),
            connector_id="jira_dc_conn_http",
            access_token=None,
            refresh_token=None,
            pat=TOKEN,
            access_token_expires_at=None,
            account_name="Ada",
            site=None,
            project_keys=("ENG",),
            last_synced_at=None,
            last_sync_new=None,
            last_sync_updated=None,
            last_sync_unchanged=None,
            last_sync_removed=None,
            last_sync_failed=None,
            reauthorization_required=False,
        ),
    )

    status = client.get(BASE).json()
    assert status["connected"] is True
    assert status["http_grandfather_warning"] is True
    assert status["edition"] == "data_center"

    saved = client.put(
        f"{BASE}/configuration",
        json={
            "edition": "data_center",
            "base_url": http_url,
            "expected_version": seeded.version,
        },
    )
    assert saved.status_code == 422, saved.text
    assert "https" in saved.text.lower()

    blocked_https = client.put(
        f"{BASE}/configuration",
        json={
            "edition": "data_center",
            "base_url": https_url,
            "expected_version": seeded.version,
        },
    )
    assert blocked_https.status_code == 409, blocked_https.text
    assert blocked_https.json()["code"] == "jira_disconnect_required"

    connect = client.post(f"{BASE}/pat", json={"pat": TOKEN})
    assert connect.status_code == 409, connect.text
    assert connect.json()["code"] == "jira_insecure_base_url"
    assert "HTTPS" in connect.json()["detail"]
    assert TOKEN not in connect.text

    deleted = client.delete(BASE)
    assert deleted.status_code in {200, 204}, deleted.text
    config = client.get(f"{BASE}/configuration").json()
    upgraded = client.put(
        f"{BASE}/configuration",
        json={
            "edition": "data_center",
            "base_url": https_url,
            "expected_version": config["version"],
        },
    )
    assert upgraded.status_code == 200, upgraded.text
    assert upgraded.json()["base_url"] == https_url


@pytest.mark.parametrize(
    ("myself_status", "headers", "text", "json_body", "status", "code", "detail_part"),
    [
        (
            429,
            {"Retry-After": "17"},
            "rate limited",
            None,
            502,
            "jira_request_failed",
            "Try again in 17 seconds.",
        ),
        (
            429,
            {},
            "rate limited",
            None,
            502,
            "jira_request_failed",
            "Wait a few minutes, then try again.",
        ),
        (503, {}, f"outage {TOKEN}", None, 502, "jira_request_failed", "temporarily unavailable"),
        (404, {}, "missing", None, 409, "jira_base_url_invalid", "No Jira API was found"),
        (401, {}, f"bad {TOKEN}", None, 409, "jira_reauthorization_required", "Jira rejected this token"),
        (200, {}, "<html>SSO login</html>", None, 502, "jira_request_failed", "web page instead of API"),
    ],
)
def test_pat_connect_maps_upstream_failures(
    world,
    myself_status: int,
    headers: dict[str, str],
    text: str | None,
    json_body: object | None,
    status: int,
    code: str,
    detail_part: str,
) -> None:
    _settings, server, _catalog, _ingest, client = world
    server.myself_status = myself_status
    server.myself_headers = headers
    server.myself_text = text
    server.myself_json = json_body

    response = client.post(f"{BASE}/pat", json={"pat": TOKEN})

    assert response.status_code == status
    body = response.json()
    assert body["code"] == code
    assert detail_part in body["detail"]
    assert TOKEN not in response.text
    assert TOKEN not in body["detail"]
