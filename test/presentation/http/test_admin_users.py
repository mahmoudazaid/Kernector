"""HTTP admin local users (#454)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from presentation.http.app import create_app
from presentation.http.auth_session import CSRF_HEADER
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_USERS = "/api/v1/admin/users"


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
    yield
    clear_auth_store_cache()
    get_settings.cache_clear()


def _client() -> TestClient:
    return TestClient(create_app(cors_origins=()), raise_server_exceptions=False)


def _login(client: TestClient, username: str, password: str = "secret-password") -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    return response.json()["csrf_token"]


def _admin_and_member():
    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    member = store.create_user("member", "secret-password")
    store.grant_system_admin(admin.user_id)
    return store, admin, member


def test_unauthenticated_admin_users_is_401(auth_env) -> None:
    client = _client()
    assert client.get(_USERS).status_code == 401


def test_authenticated_without_permission_is_403(auth_env) -> None:
    _admin_and_member()
    client = _client()
    _login(client, "member")
    assert client.get(_USERS).status_code == 403


def test_list_create_disable_reactivate_password_happy_path(auth_env) -> None:
    store, admin, _member = _admin_and_member()
    client = _client()
    csrf = _login(client, "admin")
    headers = {CSRF_HEADER: csrf}

    listed = client.get(_USERS)
    assert listed.status_code == 200, listed.text
    usernames = {row["username"] for row in listed.json()}
    assert usernames == {"admin", "member"}
    assert all("password" not in row for row in listed.json())
    assert all("password_hash" not in row for row in listed.json())

    created = client.post(
        _USERS,
        json={"username": "carol", "password": "carol-password-ok"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["username"] == "carol"
    assert body["status"] == "active"
    assert "password" not in body
    carol_id = body["user_id"]

    disabled = client.post(f"{_USERS}/{carol_id}/disable", headers=headers)
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["status"] == "disabled"

    reactivated = client.post(f"{_USERS}/{carol_id}/reactivate", headers=headers)
    assert reactivated.status_code == 200, reactivated.text
    assert reactivated.json()["status"] == "active"

    reset = client.post(
        f"{_USERS}/{carol_id}/password",
        json={"password": "new-carol-password"},
        headers=headers,
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["user_id"] == carol_id
    assert "password" not in reset.json()

    # New password works
    carol_client = _client()
    assert (
        carol_client.post(
            "/api/v1/auth/login",
            json={"username": "carol", "password": "new-carol-password"},
            headers={"Origin": _ORIGIN},
        ).status_code
        == 200
    )
    assert store.get_user(admin.user_id) is not None


def test_create_requires_csrf(auth_env) -> None:
    _admin_and_member()
    client = _client()
    _login(client, "admin")
    denied = client.post(
        _USERS,
        json={"username": "dave", "password": "dave-password-ok"},
    )
    assert denied.status_code == 403


def test_self_disable_is_409(auth_env) -> None:
    store, admin, _ = _admin_and_member()
    # Need a second admin so last-admin is not the reason
    other = store.create_user("other-admin", "secret-password")
    store.grant_system_admin(other.user_id)
    client = _client()
    csrf = _login(client, "admin")
    response = client.post(
        f"{_USERS}/{admin.user_id}/disable",
        headers={CSRF_HEADER: csrf},
    )
    assert response.status_code == 409
    body = response.json()
    assert body["detail"] == "cannot_disable_self"
    assert store.get_user(admin.user_id).status == "active"


def test_disable_last_admin_is_409(auth_env) -> None:
    store, admin, _ = _admin_and_member()
    # Self-disable also 409; use a users.manage-only actor against sole admin
    from application.auth.rbac_mutations import RbacMutations
    from composition.auth import build_authorization_policy
    from domain.auth.authorization import AssignmentScope

    operator = store.create_user("operator", "secret-password")
    uc = RbacMutations(
        open_uow=store.rbac_unit_of_work,
        open_read_uow=store.rbac_read_session,
        policy=build_authorization_policy(),
    )
    uc.grant_permission(
        actor_user_id=admin.user_id,
        target_user_id=operator.user_id,
        permission="system.users.manage",
        scope=AssignmentScope.system(),
    )
    op_client = _client()
    op_csrf = _login(op_client, "operator")
    last = op_client.post(
        f"{_USERS}/{admin.user_id}/disable",
        headers={CSRF_HEADER: op_csrf},
    )
    assert last.status_code == 409
    assert last.json()["detail"] == "last_system_admin"
    assert store.get_user(admin.user_id).status == "active"


def test_create_empty_password_is_422(auth_env) -> None:
    _admin_and_member()
    client = _client()
    csrf = _login(client, "admin")
    response = client.post(
        _USERS,
        json={"username": "eve", "password": ""},
        headers={CSRF_HEADER: csrf},
    )
    assert response.status_code == 422


def test_create_whitespace_username_is_422(auth_env) -> None:
    _admin_and_member()
    client = _client()
    csrf = _login(client, "admin")
    response = client.post(
        _USERS,
        json={"username": "   ", "password": "valid-password-ok"},
        headers={CSRF_HEADER: csrf},
    )
    assert response.status_code == 422


def test_create_username_over_max_length_is_422(auth_env) -> None:
    _admin_and_member()
    client = _client()
    csrf = _login(client, "admin")
    response = client.post(
        _USERS,
        json={"username": "u" * 65, "password": "valid-password-ok"},
        headers={CSRF_HEADER: csrf},
    )
    assert response.status_code == 422


def test_unknown_user_disable_is_404(auth_env) -> None:
    _admin_and_member()
    client = _client()
    csrf = _login(client, "admin")
    response = client.post(
        f"{_USERS}/usr_missing/disable",
        headers={CSRF_HEADER: csrf},
    )
    assert response.status_code == 404


def test_create_duplicate_username_is_409(auth_env) -> None:
    _admin_and_member()
    client = _client()
    csrf = _login(client, "admin")
    response = client.post(
        _USERS,
        json={"username": "member", "password": "another-password-ok"},
        headers={CSRF_HEADER: csrf},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "username_taken"


def test_auth_store_operational_error_is_500_without_path_leak() -> None:
    from infrastructure.auth.errors import AuthStoreError
    from presentation.http.routes.admin_users import _map_error

    mapped = _map_error(
        AuthStoreError(
            "could not set password and revoke sessions at "
            "/srv/kernector/data/auth.sqlite"
        )
    )
    assert mapped.status_code == 500
    assert mapped.detail == "Operational error."
    assert "/srv" not in str(mapped.detail)
    assert "sqlite" not in str(mapped.detail).lower()


def test_input_rejected_username_policy_is_422() -> None:
    from application.errors import InputRejectedError
    from presentation.http.routes.admin_users import _map_error

    mapped = _map_error(InputRejectedError("username is required"))
    assert mapped.status_code == 422
    assert mapped.detail == "username is required"
