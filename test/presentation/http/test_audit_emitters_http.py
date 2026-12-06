"""HTTP wiring for workspace audit emitters (#450)."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from composition.auth import (
    build_audit_event_store,
    build_auth_store,
    clear_auth_store_cache,
)
from composition.project.container import build_project_store
from domain.auth.audit import AuditEvent
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"


@pytest.fixture
def auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("AUTH_LOGIN_MAX_FAILURES", "3")
    monkeypatch.setenv("AUTH_LOGIN_LOCKOUT_SECONDS", "600")
    monkeypatch.setenv("AUTH_SESSION_TTL_SECONDS", "3600")
    monkeypatch.setenv("PROJECT_SQL_PATH", str(tmp_path / "projects.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_a")
    yield
    clear_auth_store_cache()
    get_settings.cache_clear()


def _client() -> TestClient:
    return TestClient(create_app(cors_origins=()), raise_server_exceptions=False)


def _login(client: TestClient, username: str, password: str = "secret-password") -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text


def _provision_member(*, workspace_id: str = "ws_a", role: str = "workspace_admin"):
    store = build_auth_store(get_settings())
    user = store.create_user("alice", "secret-password")
    store.grant_membership(user.user_id, workspace_id, role=role)
    return store, user


def test_foreign_project_probe_audit_strips_resource_id(auth_env) -> None:
    store, user = _provision_member()
    # Seed a project only in another workspace store path is single DB —
    # probe a never-granted foreign-looking id.
    client = _client()
    _login(client, "alice")
    response = client.get("/api/v1/projects/prj_foreign_probe")
    assert response.status_code == 404

    events = build_audit_event_store(get_settings()).list_for_workspace(
        "ws_a", limit=10
    )
    assert len(events) == 1
    assert events[0].action == "project.deny"
    assert events[0].outcome == "denied"
    assert events[0].resource_id is None
    assert events[0].actor_user_id == user.user_id
    assert response.json().get("title") == "Not found"
    _ = store


def test_replayed_oauth_state_appends_to_neither_workspace(auth_env, monkeypatch) -> None:
    store, _user = _provision_member(workspace_id="ws_a")
    store.grant_membership(
        store.create_user("bob", "secret-password").user_id,
        "ws_b",
        role="workspace_admin",
    )
    from presentation.http import deps as http_deps

    monkeypatch.setattr(
        http_deps,
        "complete_google_drive_oauth",
        lambda *args, **kwargs: "http://localhost:3000/documents?drive=invalid_state",
    )
    client = _client()
    _login(client, "alice")
    response = client.get(
        "/api/v1/connectors/google-drive/oauth/callback",
        params={"state": "replayed", "code": "x"},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "invalid_state" in response.headers["location"]

    audit = build_audit_event_store(get_settings())
    assert audit.list_for_workspace("ws_a", limit=10) == ()
    assert audit.list_for_workspace("ws_b", limit=10) == ()


def test_append_failure_does_not_change_project_deny_response(
    auth_env, monkeypatch
) -> None:
    _provision_member()

    class BoomStore:
        def append(self, event: AuditEvent) -> None:
            raise RuntimeError("disk full")

        def list_for_workspace(self, workspace_id: str, *, limit: int = 50):
            return ()

    monkeypatch.setattr(
        "presentation.http.audit_bridge.build_audit_event_store",
        lambda _settings: BoomStore(),
    )
    client = _client()
    _login(client, "alice")
    response = client.get("/api/v1/projects/prj_missing")
    assert response.status_code == 404
    assert "disk full" not in response.text


def test_jira_configuration_put_emits_allowed(auth_env, monkeypatch, tmp_path) -> None:
    store, user = _provision_member(role="workspace_admin")
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    get_settings.cache_clear()
    from presentation.http import deps as http_deps

    monkeypatch.setattr(
        http_deps._HubJiraConnectionProbe,
        "has_cloud_grant",
        lambda self, workspace_id: False,
    )
    monkeypatch.setattr(
        http_deps._HubJiraConnectionProbe,
        "has_dc_credential",
        lambda self, workspace_id: False,
    )
    client = _client()
    _login(client, "alice")
    response = client.put(
        "/api/v1/connectors/jira/configuration",
        json={"edition": "cloud", "expected_version": 0},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 1
    events = build_audit_event_store(get_settings()).list_for_workspace(
        "ws_a", limit=10
    )
    assert any(
        event.action == "connector.configuration.put"
        and event.outcome == "allowed"
        and event.resource_id == "jira"
        and event.actor_user_id == user.user_id
        for event in events
    )
    _ = store


def test_oauth_start_emits_allowed_for_trusted_workspace(auth_env, monkeypatch) -> None:
    store, user = _provision_member()
    from presentation.http import deps as http_deps

    monkeypatch.setattr(
        http_deps,
        "start_google_drive_oauth",
        lambda *args, **kwargs: "https://accounts.google.com/o/oauth2/auth?state=abc",
    )
    monkeypatch.setattr(
        http_deps,
        "require_process_bound_workspace",
        lambda *args, **kwargs: None,
    )
    client = _client()
    _login(client, "alice")
    response = client.get(
        "/api/v1/connectors/google-drive/oauth/start",
        follow_redirects=False,
    )
    assert response.status_code == 302
    events = build_audit_event_store(get_settings()).list_for_workspace(
        "ws_a", limit=10
    )
    assert len(events) == 1
    assert events[0].action == "connector.oauth.start"
    assert events[0].outcome == "allowed"
    assert events[0].resource_id == "google_drive"
    assert events[0].actor_user_id == user.user_id
    _ = store
    _ = parse_qs, urlparse, build_project_store


def test_unknown_document_content_emits_catalog_deny_without_resource_id(
    auth_env, monkeypatch
) -> None:
    store, user = _provision_member()
    from composition.errors import UnknownUploadedDocumentError
    from presentation.http import deps as http_deps
    from presentation.http.deps import DocumentOperations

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
    app.dependency_overrides[http_deps.get_document_operations] = lambda: ops
    client = TestClient(app, raise_server_exceptions=False)
    _login(client, "alice")
    response = client.get("/api/v1/documents/doc_foreign/content")
    assert response.status_code == 404
    events = build_audit_event_store(get_settings()).list_for_workspace(
        "ws_a", limit=10
    )
    assert len(events) == 1
    assert events[0].action == "catalog.deny"
    assert events[0].outcome == "denied"
    assert events[0].resource_id is None
    assert events[0].actor_user_id == user.user_id
    _ = store


def test_unknown_document_chunks_emits_retrieval_deny_without_resource_id(
    auth_env,
) -> None:
    store, user = _provision_member()
    from composition.errors import UnknownUploadedDocumentError
    from presentation.http import deps as http_deps
    from presentation.http.deps import DocumentOperations

    def boom_chunks(*_a, **_k):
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
    app.dependency_overrides[http_deps.get_document_operations] = lambda: ops
    client = TestClient(app, raise_server_exceptions=False)
    _login(client, "alice")
    response = client.get(
        "/api/v1/documents/doc_foreign/chunks",
        params={"source_type": "knowledge_document"},
    )
    assert response.status_code == 404
    events = build_audit_event_store(get_settings()).list_for_workspace(
        "ws_a", limit=10
    )
    assert len(events) == 1
    assert events[0].action == "retrieval.deny"
    assert events[0].outcome == "denied"
    assert events[0].resource_id is None
    assert events[0].actor_user_id == user.user_id
    _ = store
