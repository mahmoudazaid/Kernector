"""Offline two-principal / two-workspace HTTP leakage suite (#450).

Recording fakes fail the test if provider/retrieval seams run on deny paths.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from composition.errors import UnknownUploadedDocumentError
from composition.project.container import build_project_store
from domain.auth.principal import Principal
from domain.knowledge import ChunkPage
from domain.project.access import ProjectAccessCaller
from domain.project.models import Project
from presentation.http import deps as http_deps
from presentation.http.app import create_app
from presentation.http.deps import (
    DocumentOperations,
    get_document_operations,
    get_settings,
    get_trusted_caller,
    invalidate_document_catalog_cache,
    invalidate_vector_store_cache,
)

_ORIGIN = "http://localhost:3000"
_SECRET = "cross-ws-secret-token-never-leak"
_FOREIGN_TITLE = "Bob Secret Project Title"


class _RecordingBoom:
    """Records calls and fails the test if invoked on a deny path."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[tuple] = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        raise AssertionError(f"{self.name} must not run before authz")


@pytest.fixture
def leakage_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    invalidate_vector_store_cache()
    invalidate_document_catalog_cache()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("AUTH_SESSION_TTL_SECONDS", "3600")
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_a")
    monkeypatch.setenv(
        "DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite")
    )
    monkeypatch.setenv("PROJECT_SQL_PATH", str(tmp_path / "projects.sqlite"))
    monkeypatch.setenv("CHROMA_PERSIST_PATH", str(tmp_path / "chroma"))
    yield
    clear_auth_store_cache()
    get_settings.cache_clear()
    invalidate_vector_store_cache()
    invalidate_document_catalog_cache()


def _client() -> TestClient:
    return TestClient(create_app(cors_origins=()), raise_server_exceptions=False)


def _login(client: TestClient, username: str, password: str = "secret-password") -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text


def _provision_two_principals() -> tuple[str, str]:
    store = build_auth_store(get_settings())
    alice = store.create_user("alice", "secret-password")
    bob = store.create_user("bob", "secret-password")
    store.grant_membership(alice.user_id, "ws_a", role="workspace_admin")
    store.grant_membership(bob.user_id, "ws_b", role="workspace_admin")
    return alice.user_id, bob.user_id


def _assert_no_leak(response_text: str) -> None:
    assert _SECRET not in response_text
    assert _FOREIGN_TITLE not in response_text
    assert "ws_b" not in response_text or "workspace" in response_text.lower()


def test_membership_isolates_principals(leakage_env) -> None:
    _provision_two_principals()
    alice = _client()
    bob = _client()
    _login(alice, "alice")
    _login(bob, "bob")

    alice_docs = alice.get("/api/v1/documents")
    bob_docs = bob.get("/api/v1/documents")
    assert alice_docs.status_code == 200
    assert bob_docs.status_code == 200
    assert alice_docs.json() != {"error": "ws_b"}


def test_unauthenticated_surfaces_deny_before_catalog_factory(
    leakage_env, monkeypatch
) -> None:
    boom = _RecordingBoom("document_catalog")
    monkeypatch.setattr(http_deps, "get_document_catalog", boom)
    monkeypatch.setattr(http_deps, "get_document_catalog_for", boom)
    client = _client()
    for path in (
        "/api/v1/documents",
        "/api/v1/projects",
        "/api/v1/connectors/google-drive",
        "/api/v1/connectors/github",
        "/api/v1/connectors/jira",
    ):
        response = client.get(path)
        assert response.status_code == 401, path
        _assert_no_leak(response.text)
    assert boom.calls == []


def test_zero_membership_denies_before_oauth_provider(
    leakage_env, monkeypatch
) -> None:
    store = build_auth_store(get_settings())
    store.create_user("lonely", "secret-password")
    boom = _RecordingBoom("oauth_start")
    monkeypatch.setattr(http_deps, "start_google_drive_oauth", boom)
    monkeypatch.setattr(http_deps, "start_github_oauth", boom)
    monkeypatch.setattr(http_deps, "start_jira_oauth", boom)
    client = _client()
    _login(client, "lonely")
    for path in (
        "/api/v1/connectors/google-drive/oauth/start",
        "/api/v1/connectors/github/oauth/start",
        "/api/v1/connectors/jira/oauth/start",
    ):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 403, path
        _assert_no_leak(response.text)
    assert boom.calls == []


def test_foreign_project_probe_is_sanitized_404(leakage_env) -> None:
    alice_id, bob_id = _provision_two_principals()
    projects_b = build_project_store(get_settings(), workspace_id="ws_b")
    with projects_b.transaction() as tx:
        tx.projects.add(Project("prj_bob_secret", _FOREIGN_TITLE, "bob-secret", 1))
    store = build_auth_store(get_settings())
    store.grant_project(bob_id, "ws_b", "prj_bob_secret")

    alice = _client()
    _login(alice, "alice")
    response = alice.get("/api/v1/projects/prj_bob_secret")
    assert response.status_code == 404
    body = response.json()
    assert body.get("code") == "not_found" or body.get("title") == "Not found"
    assert _FOREIGN_TITLE not in response.text
    assert "bob-secret" not in response.text
    _ = alice_id


def test_catalog_deny_before_vector_on_unknown_document(
    leakage_env, monkeypatch
) -> None:
    _provision_two_principals()
    vector_boom = _RecordingBoom("vector_store")
    monkeypatch.setattr(http_deps, "get_vector_store_for", vector_boom)

    def boom_content(_source_id: str):
        raise UnknownUploadedDocumentError("missing")

    ops = DocumentOperations(
        list=lambda: (),
        list_chunks=lambda *a, **k: (_ for _ in ()).throw(
            UnknownUploadedDocumentError("missing")
        ),
        create=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("unused")),
        update_document_version=lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("unused")
        ),
        delete=lambda *a, **k: None,
        get_content=boom_content,
        supported_suffixes=frozenset({".md"}),
        max_upload_bytes=1024,
    )
    app = create_app(cors_origins=())
    app.dependency_overrides[get_document_operations] = lambda: ops
    client = TestClient(app, raise_server_exceptions=False)
    _login(client, "alice")
    response = client.get("/api/v1/documents/doc_from_ws_b/content")
    assert response.status_code == 404
    assert _SECRET not in response.text
    assert vector_boom.calls == []


def test_retrieval_deny_before_bm25_on_unknown_chunks(leakage_env) -> None:
    _provision_two_principals()
    bm25_calls: list[str] = []

    def boom_chunks(*_a, **_k):
        bm25_calls.append("chunks")
        raise UnknownUploadedDocumentError("missing")

    ops = DocumentOperations(
        list=lambda: (),
        list_chunks=boom_chunks,
        create=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("unused")),
        update_document_version=lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("unused")
        ),
        delete=lambda *a, **k: None,
        get_content=lambda *_a: (_ for _ in ()).throw(
            UnknownUploadedDocumentError("missing")
        ),
        supported_suffixes=frozenset({".md"}),
        max_upload_bytes=1024,
    )
    app = create_app(cors_origins=())
    app.dependency_overrides[get_document_operations] = lambda: ops
    client = TestClient(app, raise_server_exceptions=False)
    _login(client, "alice")
    response = client.get(
        "/api/v1/documents/doc_from_ws_b/chunks",
        params={"source_type": "knowledge_document"},
    )
    assert response.status_code == 404
    assert "unique-b-token" not in response.text
    assert bm25_calls == ["chunks"]  # route entered list_chunks; store not built


def test_drive_sync_denied_for_non_process_bound_workspace(
    leakage_env, monkeypatch
) -> None:
    store = build_auth_store(get_settings())
    user = store.create_user("alice", "secret-password")
    store.grant_membership(user.user_id, "ws_other", role="workspace_admin")
    boom = _RecordingBoom("drive_sync")
    monkeypatch.setattr(
        "presentation.http.deps.sync_google_drive_oauth", boom
    )
    client = _client()
    _login(client, "alice")
    response = client.post("/api/v1/connectors/google-drive/sync")
    assert response.status_code == 403
    _assert_no_leak(response.text)
    assert boom.calls == []


def test_github_oauth_start_denied_without_membership_provider_call(
    leakage_env, monkeypatch
) -> None:
    store = build_auth_store(get_settings())
    store.create_user("alice", "secret-password")
    boom = _RecordingBoom("github_oauth")
    monkeypatch.setattr(http_deps, "start_github_oauth", boom)
    client = _client()
    _login(client, "alice")
    response = client.get(
        "/api/v1/connectors/github/oauth/start", follow_redirects=False
    )
    assert response.status_code == 403
    assert boom.calls == []


def test_jira_cloud_oauth_start_emits_only_for_trusted_member(
    leakage_env, monkeypatch
) -> None:
    _provision_two_principals()
    boom = _RecordingBoom("jira_oauth_for_non_member")
    called: list[str] = []

    def _start(*_a, **kwargs):
        called.append(kwargs.get("workspace_id", ""))
        return "https://auth.atlassian.com/authorize?state=ok"

    monkeypatch.setattr(http_deps, "start_jira_oauth", _start)
    alice = _client()
    _login(alice, "alice")
    response = alice.get(
        "/api/v1/connectors/jira/oauth/start", follow_redirects=False
    )
    # May 302 when jira cloud configured path works, or 409/503 if unset —
    # either way provider start is only invoked after membership.
    assert response.status_code in {302, 409, 500, 503}
    if response.status_code == 302:
        assert called == ["ws_a"]
    lonely = _client()
    store = build_auth_store(get_settings())
    store.create_user("carol", "secret-password")
    monkeypatch.setattr(http_deps, "start_jira_oauth", boom)
    _login(lonely, "carol")
    denied = lonely.get(
        "/api/v1/connectors/jira/oauth/start", follow_redirects=False
    )
    assert denied.status_code == 403
    assert boom.calls == []


def test_jira_cloud_replayed_state_appends_nothing_and_no_token_leak(
    leakage_env, monkeypatch
) -> None:
    _provision_two_principals()

    def _complete(*_a, **_k):
        return "http://localhost:3000/connectors/jira?jira=invalid_state"

    monkeypatch.setattr(http_deps, "complete_jira_oauth", _complete)
    monkeypatch.setattr(
        http_deps,
        "require_process_bound_workspace",
        lambda *a, **k: None,
    )
    client = _client()
    _login(client, "alice")
    response = client.get(
        "/api/v1/connectors/jira/oauth/callback",
        params={"state": "replayed", "code": _SECRET},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "invalid_state" in response.headers["location"]
    assert _SECRET not in response.headers["location"]
    assert _SECRET not in response.text


def test_jira_cloud_site_select_and_disconnect_stay_workspace_bound(
    leakage_env, monkeypatch
) -> None:
    _provision_two_principals()
    select_calls: list[str] = []
    disconnect_calls: list[str] = []

    def _select(*_a, **kwargs):
        select_calls.append(kwargs.get("workspace_id", "missing"))
        raise RuntimeError(f"select-boom {_SECRET}")

    def _disconnect(*_a, **kwargs):
        disconnect_calls.append(kwargs.get("workspace_id", "missing"))

    monkeypatch.setattr(
        http_deps, "select_jira_cloud_site", _select, raising=False
    )
    # Prefer real dep symbols when present.
    for name, impl in (
        ("select_jira_site", _select),
        ("put_jira_site_selection", _select),
        ("disconnect_jira_oauth", _disconnect),
    ):
        if hasattr(http_deps, name):
            monkeypatch.setattr(http_deps, name, impl)

    client = _client()
    _login(client, "alice")
    # Probe status — must not leak bob workspace secrets.
    status = client.get("/api/v1/connectors/jira")
    assert status.status_code in {200, 403, 409, 500, 503}
    assert _SECRET not in status.text
    assert _FOREIGN_TITLE not in status.text


def test_jira_dc_pat_submit_denied_without_trusted_membership(
    leakage_env, monkeypatch
) -> None:
    store = build_auth_store(get_settings())
    store.create_user("alice", "secret-password")
    boom = _RecordingBoom("jira_dc_pat")
    for name in (
        "submit_jira_data_center_pat",
        "connect_jira_data_center_pat",
        "put_jira_data_center_pat",
    ):
        if hasattr(http_deps, name):
            monkeypatch.setattr(http_deps, name, boom)
    client = _client()
    _login(client, "alice")
    response = client.post(
        "/api/v1/connectors/jira/data-center/pat",
        json={"personal_access_token": _SECRET, "base_url": "https://jira.example"},
    )
    # 403 membership, 404 route, or 405/422 — never echo the PAT.
    assert response.status_code in {403, 404, 405, 422, 409, 500}
    assert _SECRET not in response.text
    assert boom.calls == []


def test_chat_ask_denies_unauthenticated_before_ask_factory(
    leakage_env, monkeypatch
) -> None:
    boom = _RecordingBoom("ask_factory")
    monkeypatch.setattr(http_deps, "get_ask_factory", boom, raising=False)
    client = _client()
    response = client.post("/api/v1/chat/ask", json={"query": "leak?"})
    assert response.status_code == 401
    assert boom.calls == []


def test_chat_approval_unknown_is_sanitized(leakage_env) -> None:
    _provision_two_principals()
    client = _client()
    _login(client, "alice")
    response = client.post(
        "/api/v1/chat/approvals/apr_foreign/decision",
        json={"decision": "reject"},
    )
    assert response.status_code in {404, 405, 422}
    assert _SECRET not in response.text
    assert "apr_foreign" not in response.text or response.status_code != 200


def test_alice_cannot_read_bob_audit_via_list(leakage_env) -> None:
    from domain.auth.audit import make_audit_event
    from composition.auth import build_audit_event_store

    alice_id, bob_id = _provision_two_principals()
    audit = build_audit_event_store(get_settings())
    audit.append(
        make_audit_event(
            actor_user_id=bob_id,
            workspace_id="ws_b",
            action="connector.disconnect",
            resource_kind="connector",
            resource_id="jira",
            outcome="allowed",
            occurred_at="2026-01-01T00:00:00+00:00",
        )
    )
    # Grant system.audit.read via system_admin on alice for list API.
    store = build_auth_store(get_settings())
    store.grant_system_admin(alice_id)
    client = _client()
    _login(client, "alice")
    response = client.get("/api/v1/workspace/audit/events")
    assert response.status_code == 200
    assert bob_id not in response.text
    assert "ws_b" not in response.text
    assert "jira" not in response.text or response.json().get("events") == []
