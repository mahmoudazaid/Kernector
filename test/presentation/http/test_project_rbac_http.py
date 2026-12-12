"""HTTP RBAC dual-check for projects (#456)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from composition.project.container import build_project_store
from domain.project.models import Project
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_PROBLEM = "application/problem+json"


@pytest.fixture(autouse=True)
def _auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    monkeypatch.setenv("DOMAIN_TOOL_PACKS", "")
    yield
    clear_auth_store_cache()
    get_settings.cache_clear()


def _login(username: str, password: str = "secret-password") -> TestClient:
    client = TestClient(create_app(cors_origins=()), raise_server_exceptions=False)
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 200, response.text
    return client


def _seed_projects() -> tuple[str, str]:
    settings = get_settings()
    store = build_auth_store(settings)
    projects = build_project_store(settings)
    with projects.transaction() as tx:
        tx.projects.add(Project("prj_a", "A", "a", 1))
        tx.projects.add(Project("prj_b", "B", "b", 1))
    return "prj_a", "prj_b"


def test_unauthenticated_projects_is_401() -> None:
    client = TestClient(create_app(cors_origins=()), raise_server_exceptions=False)
    response = client.get("/api/v1/projects")
    assert response.status_code == 401


def test_viewer_can_read_but_not_write_or_create() -> None:
    store = build_auth_store(get_settings())
    user = store.create_user("viewer", "secret-password")
    store.grant_membership(user.user_id, "test-workspace", role="viewer")
    prj_a, _prj_b = _seed_projects()
    store.grant_project(user.user_id, "test-workspace", prj_a)
    client = _login("viewer")

    listed = client.get("/api/v1/projects")
    assert listed.status_code == 200
    assert [p["project_id"] for p in listed.json()] == [prj_a]

    detail = client.get(f"/api/v1/projects/{prj_a}")
    assert detail.status_code == 200

    create = client.post("/api/v1/projects", json={"name": "N", "slug": "n"})
    assert create.status_code == 403

    write = client.post(
        f"/api/v1/projects/{prj_a}/sources",
        json={
            "connector_id": "gh-1",
            "scope_kind": "repo",
            "scope_value": "acme/lib",
            "roles": [],
            "acknowledged_shared_with": [],
        },
    )
    assert write.status_code == 404
    assert write.headers["content-type"].startswith(_PROBLEM)


def test_member_can_write_granted_project_but_not_create() -> None:
    store = build_auth_store(get_settings())
    user = store.create_user("member", "secret-password")
    store.grant_membership(user.user_id, "test-workspace", role="member")
    prj_a, _ = _seed_projects()
    store.grant_project(user.user_id, "test-workspace", prj_a)
    client = _login("member")

    create = client.post("/api/v1/projects", json={"name": "N", "slug": "n"})
    assert create.status_code == 403

    # Deny path before side effects: unknown project stays 404.
    missing = client.post(
        "/api/v1/projects/prj_missing/sources",
        json={
            "connector_id": "gh-1",
            "scope_kind": "repo",
            "scope_value": "acme/lib",
            "roles": [],
            "acknowledged_shared_with": [],
        },
    )
    assert missing.status_code == 404


def test_mixed_project_list_applies_dual_check_per_item() -> None:
    store = build_auth_store(get_settings())
    user = store.create_user("alice", "secret-password")
    store.grant_membership(user.user_id, "test-workspace", role="viewer")
    prj_a, prj_b = _seed_projects()
    store.grant_project(user.user_id, "test-workspace", prj_a)
    # prj_b exists but is not granted — dual-check must omit it.
    client = _login("alice")
    listed = client.get("/api/v1/projects").json()
    assert [p["project_id"] for p in listed] == [prj_a]
    assert prj_b not in {p["project_id"] for p in listed}


def test_foreign_project_is_sanitized_404() -> None:
    store = build_auth_store(get_settings())
    user = store.create_user("alice", "secret-password")
    store.grant_membership(user.user_id, "test-workspace", role="member")
    client = _login("alice")
    response = client.get("/api/v1/projects/prj_foreign")
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


def test_system_admin_lists_and_reads_projects_without_membership_or_grant() -> None:
    """#509: active System Admin isolation bypass under trusted workspace."""
    from presentation.http.auth_session import CSRF_HEADER

    store = build_auth_store(get_settings())
    admin = store.create_user("admin", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.create_workspace(
        "test-workspace", name="Test", created_by_user_id=admin.user_id
    )
    prj_a, prj_b = _seed_projects()
    client = _login("admin")
    csrf = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    ).json()["csrf_token"]
    selected = client.put(
        "/api/v1/me/workspace",
        json={"workspace_id": "test-workspace"},
        headers={CSRF_HEADER: csrf},
    )
    assert selected.status_code == 200, selected.text

    listed = client.get("/api/v1/projects")
    assert listed.status_code == 200, listed.text
    ids = {p["project_id"] for p in listed.json()}
    assert prj_a in ids and prj_b in ids

    detail = client.get(f"/api/v1/projects/{prj_a}")
    assert detail.status_code == 200

    create = client.post("/api/v1/projects", json={"name": "AdminN", "slug": "admin-n"})
    assert create.status_code == 201, create.text
    created_id = create.json()["project_id"]
    # Admin without membership: no synthetic grant row.
    granted = {
        g.project_id
        for g in store.list_project_grants(admin.user_id, "test-workspace")
    }
    assert created_id not in granted


def test_member_system_admin_create_still_grants_project() -> None:
    """#707: member-admins still get a grant so demotion keeps project access."""
    from presentation.http.auth_session import CSRF_HEADER

    store = build_auth_store(get_settings())
    keeper = store.create_user("admin-keeper", "secret-password")
    store.grant_system_admin(keeper.user_id)
    admin = store.create_user("admin-member", "secret-password")
    store.grant_system_admin(admin.user_id)
    store.create_workspace(
        "test-workspace", name="Test", created_by_user_id=admin.user_id
    )
    store.grant_membership(admin.user_id, "test-workspace", role="workspace_admin")
    _seed_projects()
    client = _login("admin-member")
    csrf = client.post(
        "/api/v1/auth/login",
        json={"username": "admin-member", "password": "secret-password"},
        headers={"Origin": _ORIGIN},
    ).json()["csrf_token"]
    selected = client.put(
        "/api/v1/me/workspace",
        json={"workspace_id": "test-workspace"},
        headers={CSRF_HEADER: csrf},
    )
    assert selected.status_code == 200, selected.text

    create = client.post(
        "/api/v1/projects", json={"name": "MemberAdminN", "slug": "member-admin-n"}
    )
    assert create.status_code == 201, create.text
    created_id = create.json()["project_id"]
    granted = {
        g.project_id
        for g in store.list_project_grants(admin.user_id, "test-workspace")
    }
    assert created_id in granted

    assert store.revoke_system_admin(admin.user_id) is True
    detail = client.get(f"/api/v1/projects/{created_id}")
    assert detail.status_code == 200, detail.text
