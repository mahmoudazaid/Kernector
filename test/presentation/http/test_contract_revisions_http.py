"""HTTP contract for workspace-scoped contract revisions (#737)."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from composition.auth import build_auth_store, clear_auth_store_cache
from presentation.http.app import create_app
from presentation.http.deps import get_settings

_ORIGIN = "http://localhost:3000"
_PROBLEM = "application/problem+json"
RAW = b'{"openapi":"3.0.3","info":{"title":"t","version":"1"},"paths":{}}'
RAW_V2 = b'{"openapi":"3.0.3","info":{"title":"t","version":"2"},"paths":{}}'
INVALID = b"not-a-spec"


@pytest.fixture(autouse=True)
def _auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    monkeypatch.setenv("AUTH_TRUSTED_ORIGINS", _ORIGIN)
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "test-workspace")
    monkeypatch.setenv(
        "CONTRACT_CHANGE_SQL_PATH", str(tmp_path / "contract_change" / "revisions.sqlite")
    )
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


def _admin() -> tuple[TestClient, str]:
    store = build_auth_store(get_settings())
    user = store.create_user("alice", "secret-password")
    store.grant_membership(user.user_id, "test-workspace", role="workspace_admin")
    client = _login("alice")
    created = client.post("/api/v1/projects", json={"name": "API", "slug": "api"})
    assert created.status_code == 201, created.text
    return client, created.json()["project_id"]


def _ingest(
    client: TestClient,
    project_id: str,
    raw: bytes = RAW,
    *,
    contract_id: str = "billing",
    source_id: str = "spec.json",
):
    return client.post(
        f"/api/v1/projects/{project_id}/contracts/{contract_id}/revisions",
        files={"file": ("spec.json", raw, "application/json")},
        data={
            "source_type": "upload",
            "source_id": source_id,
            "media_hint": "json",
            "declared_format": "openapi_3_0",
        },
    )


def test_unauthenticated_list_is_401() -> None:
    client = TestClient(create_app(cors_origins=()), raise_server_exceptions=False)
    response = client.get("/api/v1/projects/prj_missing/contracts/billing/revisions")
    assert response.status_code == 401


def test_ingest_list_and_get_revision() -> None:
    client, project_id = _admin()
    created = _ingest(client, project_id)
    assert created.status_code == 201, created.text
    body = created.json()
    revision_id = body["revision_id"]
    assert body["contract_id"] == "billing"
    assert body["project_id"] == project_id
    assert base64.b64decode(body["original_b64"]) == RAW
    assert body["normalized_b64"]
    listed = client.get(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions"
    )
    assert listed.status_code == 200
    items = listed.json()["revisions"]
    assert [item["revision_id"] for item in items] == [revision_id]
    assert "original_b64" not in items[0]
    loaded = client.get(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions/{revision_id}"
    )
    assert loaded.status_code == 200
    assert loaded.json()["revision_id"] == revision_id


def _oas30_with_ref(ref: str) -> bytes:
    return json.dumps(
        {
            "openapi": "3.0.3",
            "info": {"title": "t", "version": "1"},
            "paths": {
                "/x": {
                    "get": {
                        "responses": {
                            "200": {
                                "description": "ok",
                                "content": {
                                    "application/json": {
                                        "schema": {"$ref": ref}
                                    }
                                },
                            }
                        }
                    }
                }
            },
        }
    ).encode()


def _ingest_with_companion(
    client: TestClient,
    project_id: str,
    *,
    companion_path: str,
    spec: bytes,
    companion: bytes,
):
    return client.post(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions",
        files=[
            ("file", ("spec.json", spec, "application/json")),
            ("companions", ("pet.json", companion, "application/json")),
        ],
        data={
            "source_type": "upload",
            "source_id": "spec.json",
            "media_hint": "json",
            "declared_format": "openapi_3_0",
            "companion_paths": companion_path,
        },
    )


def test_ingest_strips_leading_dot_slash_from_companion_path() -> None:
    client, project_id = _admin()
    spec = _oas30_with_ref("./pet.json#/Pet")
    companion = b'{"Pet":{"type":"string"}}\n'
    created = _ingest_with_companion(
        client,
        project_id,
        companion_path="./pet.json",
        spec=spec,
        companion=companion,
    )
    assert created.status_code == 201, created.text
    companions = created.json()["companions"]
    assert [item["relative_path"] for item in companions] == ["pet.json"]
    bare = _ingest_with_companion(
        client,
        project_id,
        companion_path="pet.json",
        spec=spec,
        companion=companion,
    )
    assert bare.status_code == 200, bare.text
    assert bare.json()["revision_id"] == created.json()["revision_id"]


def test_ingest_rejects_unsafe_companion_path_after_dot_slash_strip() -> None:
    client, project_id = _admin()
    created = _ingest_with_companion(
        client,
        project_id,
        companion_path="./../secret.json",
        spec=_oas30_with_ref("pet.json"),
        companion=b'{"type":"string"}\n',
    )
    assert created.status_code == 422, created.text


def test_idempotent_ingest_returns_200_and_first_provenance() -> None:
    client, project_id = _admin()
    first = _ingest(client, project_id, source_id="first.json")
    again = _ingest(client, project_id, source_id="second.json")
    assert first.status_code == 201
    assert again.status_code == 200
    assert again.json()["revision_id"] == first.json()["revision_id"]
    assert again.json()["source_id"] == "first.json"


def test_normalization_failure_is_422_and_history_stays_empty() -> None:
    client, project_id = _admin()
    failed = _ingest(client, project_id, INVALID)
    assert failed.status_code == 422
    listed = client.get(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions"
    )
    assert listed.status_code == 200
    assert listed.json()["revisions"] == []


def test_missing_project_is_sanitized_404() -> None:
    client, _project_id = _admin()
    response = client.get(
        "/api/v1/projects/prj_missing/contracts/billing/revisions"
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "The requested resource was not found."


def test_empty_history_list() -> None:
    client, project_id = _admin()
    listed = client.get(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions"
    )
    assert listed.status_code == 200
    assert listed.json() == {"revisions": []}


def test_selection_round_trip_and_unset_is_404() -> None:
    client, project_id = _admin()
    unset = client.get(
        f"/api/v1/projects/{project_id}/contracts/billing/selection"
    )
    assert unset.status_code == 404
    baseline = _ingest(client, project_id, RAW, source_id="a.json").json()
    candidate = _ingest(client, project_id, RAW_V2, source_id="b.json").json()
    selected = client.put(
        f"/api/v1/projects/{project_id}/contracts/billing/selection",
        json={
            "baseline_revision_id": baseline["revision_id"],
            "candidate_revision_id": candidate["revision_id"],
        },
    )
    assert selected.status_code == 200, selected.text
    loaded = client.get(
        f"/api/v1/projects/{project_id}/contracts/billing/selection"
    )
    assert loaded.status_code == 200
    assert loaded.json() == {
        "baseline_revision_id": baseline["revision_id"],
        "candidate_revision_id": candidate["revision_id"],
    }


def test_selection_mismatch_is_422() -> None:
    client, project_id = _admin()
    stored = _ingest(client, project_id).json()
    response = client.put(
        f"/api/v1/projects/{project_id}/contracts/billing/selection",
        json={
            "baseline_revision_id": stored["revision_id"],
            "candidate_revision_id": stored["revision_id"],
        },
    )
    assert response.status_code == 422


def test_viewer_can_read_and_cannot_ingest() -> None:
    admin, project_id = _admin()
    stored = _ingest(admin, project_id)
    assert stored.status_code == 201
    store = build_auth_store(get_settings())
    viewer = store.create_user("viewer", "secret-password")
    store.grant_membership(viewer.user_id, "test-workspace", role="viewer")
    store.grant_project(viewer.user_id, "test-workspace", project_id)
    client = _login("viewer")
    listed = client.get(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions"
    )
    assert listed.status_code == 200
    denied = _ingest(client, project_id, RAW_V2, source_id="v2.json")
    assert denied.status_code == 404
    assert denied.json()["detail"] == "The requested resource was not found."
    baseline = stored.json()
    candidate = _ingest(admin, project_id, RAW_V2, source_id="v2.json")
    assert candidate.status_code == 201
    selected = admin.put(
        f"/api/v1/projects/{project_id}/contracts/billing/selection",
        json={
            "baseline_revision_id": baseline["revision_id"],
            "candidate_revision_id": candidate.json()["revision_id"],
        },
    )
    assert selected.status_code == 200, selected.text
    viewer_select = client.put(
        f"/api/v1/projects/{project_id}/contracts/billing/selection",
        json={
            "baseline_revision_id": candidate.json()["revision_id"],
            "candidate_revision_id": baseline["revision_id"],
        },
    )
    assert viewer_select.status_code == 404
    assert viewer_select.json()["detail"] == "The requested resource was not found."
    loaded = admin.get(
        f"/api/v1/projects/{project_id}/contracts/billing/selection"
    )
    assert loaded.status_code == 200
    assert loaded.json() == {
        "baseline_revision_id": baseline["revision_id"],
        "candidate_revision_id": candidate.json()["revision_id"],
    }


def test_single_file_over_limit_keeps_per_file_413_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "100000")
    get_settings.cache_clear()
    client, project_id = _admin()
    primary = RAW + (b" " * (100_001 - len(RAW)))
    response = _ingest(client, project_id, primary)
    assert response.status_code == 413, response.text
    assert response.json()["detail"] == (
        "Upload must be at most 100000 bytes; this file is 100001 bytes."
    )
    listed = client.get(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions"
    )
    assert listed.status_code == 200
    assert listed.json()["revisions"] == []


def test_shared_upload_budget_rejects_combined_oversize(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "100000")
    get_settings.cache_clear()
    client, project_id = _admin()
    companion = b"x" * 60_000
    primary = RAW + (b" " * (50_000 - len(RAW)))
    response = client.post(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions",
        files=[
            ("file", ("spec.json", primary, "application/json")),
            ("companions", ("extra.json", companion, "application/json")),
        ],
        data={
            "source_type": "upload",
            "source_id": "spec.json",
            "media_hint": "json",
            "declared_format": "openapi_3_0",
            "companion_paths": "extra.json",
        },
    )
    assert response.status_code == 413, response.text
    assert response.json()["detail"] == "Upload must be at most 100000 bytes."
    listed = client.get(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions"
    )
    assert listed.status_code == 200
    assert listed.json()["revisions"] == []


def test_too_many_companions_are_rejected() -> None:
    client, project_id = _admin()
    files: list[tuple[str, tuple[str, bytes, str]]] = [
        ("file", ("spec.json", RAW, "application/json"))
    ]
    paths: list[str] = []
    for index in range(64):
        name = f"c{index}.json"
        files.append(("companions", (name, b"{}", "application/json")))
        paths.append(name)
    response = client.post(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions",
        files=files,
        data={
            "source_type": "upload",
            "source_id": "spec.json",
            "media_hint": "json",
            "declared_format": "openapi_3_0",
            "companion_paths": paths,
        },
    )
    assert response.status_code == 422, response.text
    listed = client.get(
        f"/api/v1/projects/{project_id}/contracts/billing/revisions"
    )
    assert listed.status_code == 200
    assert listed.json()["revisions"] == []
