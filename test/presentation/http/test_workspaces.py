"""HTTP workspace list (#457)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_WORKSPACES = "/api/v1/workspaces"


@pytest.fixture
def auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("AUTH_LOGIN_MAX_FAILURES", "3")
    monkeypatch.setenv("AUTH_LOGIN_LOCKOUT_SECONDS", "600")
    monkeypatch.setenv("AUTH_SESSION_TTL_SECONDS", "3600")
    yield tmp_path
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


def test_unauthenticated_workspaces_is_401(auth_env) -> None:
    assert _client().get(_WORKSPACES).status_code == 401


def test_empty_list_for_user_without_memberships(auth_env) -> None:
    store = build_auth_store(get_settings())
    store.create_user("lonely", "secret-password")
    client = _client()
    _login(client, "lonely")
    response = client.get(_WORKSPACES)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available_actions"] == []
    assert body["workspaces"] == []


def test_system_admin_lists_all_and_enters_active_without_membership(
    auth_env: Path,
) -> None:
    """#509: active System Admin enters active workspaces without membership."""
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    # No membership on ws_live — enter must still be available.
    store.create_workspace(
        "ws_live", name="Live", created_by_user_id=admin.user_id
    )
    with sqlite3.connect(auth_env / "auth.sqlite") as connection:
        connection.execute(
            "INSERT OR IGNORE INTO auth_workspaces "
            "(workspace_id, name, lifecycle, created_at, updated_at) "
            "VALUES ('ws_archived', 'Archived', 'archived', 't', 't')"
        )
        connection.commit()

    client = _client()
    _login(client, "admin")
    body = client.get(_WORKSPACES).json()
    assert body["available_actions"] == ["create_workspace"]
    by_id = {row["id"]: row for row in body["workspaces"]}
    assert "ws_live" in by_id
    assert "ws_archived" in by_id
    assert by_id["ws_archived"]["lifecycle"] == "archived"
    assert "enter_workspace" not in by_id["ws_archived"]["available_actions"]
    assert by_id["ws_live"]["role"] is None
    assert by_id["ws_live"]["available_actions"] == ["enter_workspace"]
    assert "role" in by_id["ws_archived"]
    assert by_id["ws_archived"]["role"] is None


def test_delegated_manage_lists_system_wide_without_membership_independent_enter(
    auth_env: Path,
) -> None:
    """#509: manage permission alone does not grant enter without membership."""
    from application.auth.rbac_mutations import RbacMutations
    from composition.auth.authorization import build_authorization_policy
    from domain.auth.authorization import AssignmentScope

    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    delegate = store.create_user("delegate", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.create_workspace(
        "ws_foreign", name="Foreign", created_by_user_id=admin.user_id
    )
    uc = RbacMutations(
        open_uow=store.rbac_unit_of_work,
        open_read_uow=store.rbac_read_session,
        policy=build_authorization_policy(),
    )
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=delegate.user_id,
        permission="system.workspaces.manage",
        scope=AssignmentScope.system(),
    )

    client = _client()
    _login(client, "delegate")
    body = client.get(_WORKSPACES).json()
    by_id = {row["id"]: row for row in body["workspaces"]}
    assert "ws_foreign" in by_id
    assert by_id["ws_foreign"]["role"] is None
    assert by_id["ws_foreign"]["available_actions"] == []


def test_member_lists_only_membership_workspace_with_enter(auth_env) -> None:
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    member = store.create_user("member", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.grant_membership(admin.user_id, "ws_other")
    store.grant_membership(member.user_id, "ws_mine", role="viewer")

    client = _client()
    _login(client, "member")
    body = client.get(_WORKSPACES).json()
    assert [row["id"] for row in body["workspaces"]] == ["ws_mine"]
    row = body["workspaces"][0]
    assert row["role"] == "viewer"
    assert row["available_actions"] == ["enter_workspace"]
    assert row["name"] == "ws_mine"
    assert row["lifecycle"] == "active"


def test_revoked_membership_removes_workspace_from_member_list(auth_env) -> None:
    store = build_auth_store(get_settings())
    member = store.create_user("member", "secret-password")
    store.grant_membership(member.user_id, "ws_gone")
    store.revoke_membership(member.user_id, "ws_gone")

    client = _client()
    _login(client, "member")
    body = client.get(_WORKSPACES).json()
    assert body["workspaces"] == []


def test_active_member_with_zero_project_grants_still_gets_enter(auth_env) -> None:
    store = build_auth_store(get_settings())
    member = store.create_user("member", "secret-password")
    store.grant_membership(member.user_id, "ws_empty", role="member")
    # No project grants created — readable projects would be empty.

    client = _client()
    _login(client, "member")
    body = client.get(_WORKSPACES).json()
    assert body["workspaces"][0]["available_actions"] == ["enter_workspace"]


def test_openapi_workspaces_role_is_nullable(auth_env) -> None:
    schema = _client().get("/openapi.json").json()
    path = schema["paths"][_WORKSPACES]["get"]
    ref = path["responses"]["200"]["content"]["application/json"]["schema"]
    # Resolve components if needed
    if "$ref" in ref:
        name = ref["$ref"].split("/")[-1]
        model = schema["components"]["schemas"][name]
    else:
        model = ref
    row_ref = model["properties"]["workspaces"]["items"]
    if "$ref" in row_ref:
        row = schema["components"]["schemas"][row_ref["$ref"].split("/")[-1]]
    else:
        row = row_ref
    role = row["properties"]["role"]
    assert "null" in role.get("anyOf", []) or role.get("type") == "null" or any(
        opt.get("type") == "null" for opt in role.get("anyOf", [])
    ) or role.get("nullable") is True
    # role key must be required on the row schema
    assert "role" in row.get("required", ["role"])
