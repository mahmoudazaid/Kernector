"""HTTP workspace guard policy for #448 (relaxed vs connector-retained)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from presentation.http.app import create_app
from presentation.http.deps import (
    get_settings,
    invalidate_document_catalog_cache,
    invalidate_vector_store_cache,
)

_ORIGIN = "http://localhost:3000"


@pytest.fixture
def multi_ws_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    invalidate_vector_store_cache()
    invalidate_document_catalog_cache()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "env_ws")
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("CHROMA_PERSIST_PATH", str(tmp_path / "chroma"))
    yield
    clear_auth_store_cache()
    get_settings.cache_clear()
    invalidate_vector_store_cache()
    invalidate_document_catalog_cache()


def _client() -> TestClient:
    return TestClient(create_app(cors_origins=()), raise_server_exceptions=False)


def _login(client: TestClient, *, workspace_id: str) -> None:
    store = build_auth_store(get_settings())
    user = store.create_user("alice", "secret-password")
    store.grant_membership(user.user_id, workspace_id)
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text


def test_documents_allowed_for_non_env_trusted_workspace(multi_ws_env) -> None:
    client = _client()
    _login(client, workspace_id="other_ws")
    response = client.get("/api/v1/documents")
    assert response.status_code == 200, response.text


def test_multi_membership_prefers_env_workspace_until_web_picker(
    multi_ws_env,
) -> None:
    """Preferred-env fallback keeps multi-membership logins usable (#448)."""
    client = _client()
    store = build_auth_store(get_settings())
    user = store.create_user("alice", "secret-password")
    store.grant_membership(user.user_id, "env_ws")
    store.grant_membership(user.user_id, "other_ws")
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    documents = client.get("/api/v1/documents")
    projects = client.get("/api/v1/projects")
    assert documents.status_code == 200, documents.text
    assert projects.status_code == 200, projects.text


def test_connector_sync_denied_for_non_env_workspace(multi_ws_env) -> None:
    client = _client()
    _login(client, workspace_id="other_ws")
    response = client.post("/api/v1/connectors/google-drive/sync")
    assert response.status_code == 403, response.text


def test_unauthenticated_documents_still_401(multi_ws_env) -> None:
    client = _client()
    response = client.get("/api/v1/documents")
    assert response.status_code == 401
