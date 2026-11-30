"""HTTP Workspace AI Settings contracts (#465)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from composition.providers.integration_registry import (
    reset_provider_settings_integration_registry_for_tests,
)
from composition.providers.stores import clear_workspace_ai_settings_cache
from domain.providers.probe import ProbeOutcome
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_SECRET = "test-openrouter-secret-value-001"
_VAULT_KEY = base64.b64encode(b"\x11" * 32).decode("ascii")


@pytest.fixture(autouse=True)
def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    clear_workspace_ai_settings_cache()
    reset_provider_settings_integration_registry_for_tests()
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    monkeypatch.setenv("DOMAIN_TOOL_PACKS", "")
    monkeypatch.setenv("WORKSPACE_CREDENTIAL_MASTER_KEY", _VAULT_KEY)
    monkeypatch.setenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION", "1")
    yield
    clear_auth_store_cache()
    clear_workspace_ai_settings_cache()
    reset_provider_settings_integration_registry_for_tests()
    get_settings.cache_clear()


def _client() -> TestClient:
    return TestClient(create_app(cors_origins=()), raise_server_exceptions=False)


def _login(
    username: str,
    password: str = "secret-password",
    *,
    client: TestClient | None = None,
) -> tuple[TestClient, str]:
    http = client or _client()
    response = http.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    csrf = response.json()["csrf_token"]
    return http, csrf


def _seed_workspace_admin(
    username: str = "admin",
    *,
    workspace_id: str = "test-workspace",
) -> None:
    store = build_auth_store(get_settings())
    user = store.create_user(username, "secret-password")
    store.grant_membership(user.user_id, workspace_id, role="workspace_admin")


def _csrf_headers(csrf: str) -> dict[str, str]:
    return {"Origin": _ORIGIN, "X-CSRF-Token": csrf}


def test_unauthenticated_ai_settings_is_401() -> None:
    client = _client()
    assert client.get("/api/v1/workspace/ai/providers").status_code == 401
    assert client.get("/api/v1/workspace/ai/credentials").status_code == 401
    assert (
        client.post(
            "/api/v1/workspace/ai/credentials/openrouter",
            json={"secret": _SECRET},
            headers={"Origin": _ORIGIN},
        ).status_code
        == 401
    )


@pytest.mark.parametrize("role", ["member", "viewer"])
def test_member_viewer_denied(role: str) -> None:
    store = build_auth_store(get_settings())
    user = store.create_user(role, "secret-password")
    store.grant_membership(user.user_id, "test-workspace", role=role)
    client, csrf = _login(role)
    response = client.get("/api/v1/workspace/ai/providers")
    assert response.status_code == 403
    create = client.post(
        "/api/v1/workspace/ai/credentials/openrouter",
        json={"secret": _SECRET},
        headers=_csrf_headers(csrf),
    )
    assert create.status_code == 403
    assert _SECRET not in create.text


def test_workspace_admin_create_list_get_metadata_only() -> None:
    _seed_workspace_admin()
    client, csrf = _login("admin")
    created = client.post(
        "/api/v1/workspace/ai/credentials/openrouter",
        json={"secret": _SECRET},
        headers=_csrf_headers(csrf),
    )
    assert created.status_code == 201, created.text
    assert created.headers.get("cache-control") == "no-store"
    body = created.json()
    assert body["provider"] == "openrouter"
    assert body["status"] == "active"
    assert body["key_hint"]
    assert _SECRET not in created.text
    assert "secret" not in body

    listed = client.get("/api/v1/workspace/ai/credentials")
    assert listed.status_code == 200
    assert listed.headers.get("cache-control") == "no-store"
    assert len(listed.json()) == 1
    assert _SECRET not in listed.text

    got = client.get("/api/v1/workspace/ai/credentials/openrouter")
    assert got.status_code == 200
    assert got.json()["credential_id"] == body["credential_id"]


def test_create_conflict_is_409() -> None:
    _seed_workspace_admin()
    client, csrf = _login("admin")
    headers = _csrf_headers(csrf)
    assert (
        client.post(
            "/api/v1/workspace/ai/credentials/openai",
            json={"secret": _SECRET},
            headers=headers,
        ).status_code
        == 201
    )
    conflict = client.post(
        "/api/v1/workspace/ai/credentials/openai",
        json={"secret": "another-secret-value-002"},
        headers=headers,
    )
    assert conflict.status_code == 409
    assert "another-secret-value-002" not in conflict.text


def test_revoked_then_create_new_active_summary() -> None:
    _seed_workspace_admin()
    client, csrf = _login("admin")
    headers = _csrf_headers(csrf)
    first = client.post(
        "/api/v1/workspace/ai/credentials/openai",
        json={"secret": "first-secret-value-aaaa"},
        headers=headers,
    )
    assert first.status_code == 201
    assert (
        client.post(
            "/api/v1/workspace/ai/credentials/openai/revoke",
            headers=headers,
        ).status_code
        == 200
    )
    second = client.post(
        "/api/v1/workspace/ai/credentials/openai",
        json={"secret": "second-secret-value-bbbb"},
        headers=headers,
    )
    assert second.status_code == 201, second.text
    assert second.json()["status"] == "active"
    listed = client.get("/api/v1/workspace/ai/credentials")
    assert len(listed.json()) == 1
    assert listed.json()[0]["credential_id"] == second.json()["credential_id"]


def test_disabled_only_summary() -> None:
    _seed_workspace_admin()
    client, csrf = _login("admin")
    headers = _csrf_headers(csrf)
    client.post(
        "/api/v1/workspace/ai/credentials/anthropic",
        json={"secret": _SECRET},
        headers=headers,
    )
    disabled = client.post(
        "/api/v1/workspace/ai/credentials/anthropic/disable",
        headers=headers,
    )
    assert disabled.status_code == 200
    assert disabled.json()["status"] == "disabled"
    got = client.get("/api/v1/workspace/ai/credentials/anthropic")
    assert got.status_code == 200
    assert got.json()["status"] == "disabled"


def test_csrf_required_on_mutations() -> None:
    _seed_workspace_admin()
    client, csrf = _login("admin")
    missing = client.post(
        "/api/v1/workspace/ai/credentials/openrouter",
        json={"secret": _SECRET},
        headers={"Origin": _ORIGIN},
    )
    assert missing.status_code == 403
    assert _SECRET not in missing.text

    invalid = client.post(
        "/api/v1/workspace/ai/credentials/openrouter",
        json={"secret": _SECRET},
        headers={"Origin": _ORIGIN, "X-CSRF-Token": "not-the-token"},
    )
    assert invalid.status_code == 403
    assert _SECRET not in invalid.text

    ok = client.post(
        "/api/v1/workspace/ai/credentials/openrouter",
        json={"secret": _SECRET},
        headers=_csrf_headers(csrf),
    )
    assert ok.status_code == 201

    # GET does not require CSRF
    assert client.get("/api/v1/workspace/ai/credentials").status_code == 200


def test_providers_vault_independent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WORKSPACE_CREDENTIAL_MASTER_KEY", raising=False)
    monkeypatch.delenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION", raising=False)
    get_settings.cache_clear()
    _seed_workspace_admin()
    client, _csrf = _login("admin")
    response = client.get("/api/v1/workspace/ai/providers")
    assert response.status_code == 200, response.text
    providers = response.json()
    assert {item["provider"] for item in providers} == {
        "openrouter",
        "openai",
        "anthropic",
        "gemini",
        "ollama",
    }
    assert all(item["integration_available"] is False for item in providers)
    assert response.headers.get("cache-control") == "no-store"


def test_credential_endpoints_503_without_vault(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("WORKSPACE_CREDENTIAL_MASTER_KEY", raising=False)
    monkeypatch.delenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION", raising=False)
    get_settings.cache_clear()
    _seed_workspace_admin()
    client, _csrf = _login("admin")
    response = client.get("/api/v1/workspace/ai/credentials")
    assert response.status_code == 503


class _ConfiguredProbe:
    def probe(self, provider: str, plaintext_secret: str) -> ProbeOutcome:
        _ = provider, plaintext_secret
        return ProbeOutcome.CONFIGURED


def test_credential_test_with_registered_probe() -> None:
    from composition.providers.integration_registry import (
        build_provider_settings_integration_registry,
    )

    registry = build_provider_settings_integration_registry()
    registry.register("openrouter", available=True, probe=_ConfiguredProbe())
    _seed_workspace_admin()
    client, csrf = _login("admin")
    headers = _csrf_headers(csrf)
    assert (
        client.post(
            "/api/v1/workspace/ai/credentials/openrouter",
            json={"secret": _SECRET},
            headers=headers,
        ).status_code
        == 201
    )
    probed = client.post(
        "/api/v1/workspace/ai/credentials/openrouter/test",
        headers=headers,
    )
    assert probed.status_code == 200, probed.text
    assert probed.json() == {"outcome": "configured"}
    assert _SECRET not in probed.text


def test_test_disabled_is_409_without_probe() -> None:
    from composition.providers.integration_registry import (
        build_provider_settings_integration_registry,
    )

    build_provider_settings_integration_registry().register(
        "openrouter", available=True, probe=_ConfiguredProbe()
    )
    _seed_workspace_admin()
    client, csrf = _login("admin")
    headers = _csrf_headers(csrf)
    client.post(
        "/api/v1/workspace/ai/credentials/openrouter",
        json={"secret": _SECRET},
        headers=headers,
    )
    client.post(
        "/api/v1/workspace/ai/credentials/openrouter/disable",
        headers=headers,
    )
    probed = client.post(
        "/api/v1/workspace/ai/credentials/openrouter/test",
        headers=headers,
    )
    assert probed.status_code == 409


def test_cross_workspace_isolation() -> None:
    store = build_auth_store(get_settings())
    admin_a = store.create_user("admin_a", "secret-password")
    admin_b = store.create_user("admin_b", "secret-password")
    store.grant_membership(admin_a.user_id, "ws-a", role="workspace_admin")
    store.grant_membership(admin_b.user_id, "ws-b", role="workspace_admin")

    client_a, csrf_a = _login("admin_a")
    # Prefer explicit selection when preferred env is not among memberships.
    select_a = client_a.put(
        "/api/v1/me/workspace",
        json={"workspace_id": "ws-a"},
        headers=_csrf_headers(csrf_a),
    )
    assert select_a.status_code == 200, select_a.text
    me_a = client_a.get("/api/v1/auth/me")
    csrf_a = me_a.json()["csrf_token"]

    created_a = client_a.post(
        "/api/v1/workspace/ai/credentials/openai",
        json={"secret": "secret-for-workspace-a-001"},
        headers=_csrf_headers(csrf_a),
    )
    assert created_a.status_code == 201, created_a.text

    client_b, csrf_b = _login("admin_b")
    select_b = client_b.put(
        "/api/v1/me/workspace",
        json={"workspace_id": "ws-b"},
        headers=_csrf_headers(csrf_b),
    )
    assert select_b.status_code == 200, select_b.text
    csrf_b = client_b.get("/api/v1/auth/me").json()["csrf_token"]

    listed_b = client_b.get("/api/v1/workspace/ai/credentials")
    assert listed_b.status_code == 200
    assert listed_b.json() == []

    created_b = client_b.post(
        "/api/v1/workspace/ai/credentials/openai",
        json={"secret": "secret-for-workspace-b-002"},
        headers=_csrf_headers(csrf_b),
    )
    assert created_b.status_code == 201, created_b.text
    assert created_b.json()["credential_id"] != created_a.json()["credential_id"]

    listed_a = client_a.get("/api/v1/workspace/ai/credentials")
    assert len(listed_a.json()) == 1
    assert listed_a.json()[0]["credential_id"] == created_a.json()["credential_id"]


def test_system_admin_with_trusted_workspace_allowed() -> None:
    store = build_auth_store(get_settings())
    user = store.create_user("sysadmin", "secret-password")
    store.grant_system_admin(user.user_id)
    store.grant_membership(user.user_id, "test-workspace", role="member")
    client, _csrf = _login("sysadmin")
    response = client.get("/api/v1/workspace/ai/providers")
    assert response.status_code == 200, response.text


def test_system_admin_without_workspace_denied() -> None:
    store = build_auth_store(get_settings())
    user = store.create_user("sysalone", "secret-password")
    store.grant_system_admin(user.user_id)
    client, _csrf = _login("sysalone")
    response = client.get("/api/v1/workspace/ai/providers")
    assert response.status_code == 403


def test_purpose_profile_activate_list_disable() -> None:
    _seed_workspace_admin()
    client, csrf = _login("admin")
    headers = _csrf_headers(csrf)
    cred = client.post(
        "/api/v1/workspace/ai/credentials/openai",
        json={"secret": _SECRET},
        headers=headers,
    )
    assert cred.status_code == 201
    activated = client.put(
        "/api/v1/workspace/ai/profiles/chat",
        json={
            "provider": "openai",
            "model_id": "gpt-4o-mini",
            "credential_id": cred.json()["credential_id"],
        },
        headers=headers,
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["purpose"] == "chat"
    assert activated.json()["status"] == "active"

    listed = client.get("/api/v1/workspace/ai/profiles")
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    disabled = client.post(
        "/api/v1/workspace/ai/profiles/chat/disable",
        headers=headers,
    )
    assert disabled.status_code == 200
    assert disabled.json()["status"] == "disabled"
