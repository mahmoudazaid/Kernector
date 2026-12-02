"""GitHub connector HTTP adapter — OAuth and status stubbed; no GitHub network."""

from types import SimpleNamespace
from typing import cast

from fastapi.testclient import TestClient

from application.contracts import (
    ConnectorSyncOutcome,
    ConnectorSyncResponse,
    ConnectorSyncStatus,
)
from composition import GitHubLastSync, GitHubStatus
from composition.errors import GitHubConnectorError
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller
from infrastructure.config import Settings
from presentation.http.app import create_app
from presentation.http import deps as http_deps
from presentation.http.deps import (
    get_github_disconnect,
    get_github_oauth_callback,
    get_github_oauth_start,
    get_github_project_list,
    get_github_repo_list,
    get_github_selection_read,
    get_github_selection_write,
    get_github_status,
    get_github_sync,
)


def _status(**overrides: object) -> GitHubStatus:
    values = dict(
        configured=False,
        available=True,
        connected=False,
        oauth_ready=False,
        account_login=None,
        document_count=0,
        owner=None,
        repo=None,
        project_owner=None,
        project_number=None,
        last_sync=None,
        reauthorization_required=False,
        connection_state="disconnected",
        sync_scope=None,
    )
    values.update(overrides)
    return GitHubStatus(**values)  # type: ignore[arg-type]


def test_status_returns_presentation_safe_payload() -> None:
    app = create_app()
    app.dependency_overrides[get_github_status] = lambda: _status(
        configured=True,
        oauth_ready=True,
        connected=True,
        account_login="octocat",
        owner="acme",
        repo="docs",
        document_count=2,
        connection_state="connected",
        last_sync=GitHubLastSync(
            synced_at="2026-09-13T12:00:00+00:00",
            new_count=1,
            updated_count=0,
            unchanged_count=1,
            removed_count=0,
            failed_count=0,
        ),
    )
    client = TestClient(app)
    response = client.get("/api/v1/connectors/github")
    assert response.status_code == 200
    body = response.json()
    assert body["account_login"] == "octocat"
    assert body["owner"] == "acme"
    assert body["repo"] == "docs"
    assert "access_token" not in body
    assert "refresh_token" not in body
    assert "token" not in body


def test_sync_projects_updated_and_removed_counts() -> None:
    app = create_app()
    app.dependency_overrides[get_github_status] = lambda: _status(connected=True)
    app.dependency_overrides[get_github_sync] = lambda: (
        lambda: ConnectorSyncResponse(
            outcomes=(
                ConnectorSyncOutcome("a", ConnectorSyncStatus.INGESTED, 2, 0, 0),
                ConnectorSyncOutcome("b", ConnectorSyncStatus.UPDATED, 3, 0, 0),
                ConnectorSyncOutcome("c", ConnectorSyncStatus.REMOVED, 0, 0, 0),
            )
        )
    )
    client = TestClient(app)
    response = client.post("/api/v1/connectors/github/sync")
    assert response.status_code == 200
    assert response.json() == {
        "ingested_count": 1,
        "updated_count": 1,
        "metadata_updated_count": 0,
        "skipped_count": 0,
        "failed_count": 0,
        "removed_count": 1,
        "restored_count": 0,
        "chunks_embedded": 0,
        "chunks_reused": 0,
        "outcomes": [
            {
                "source_id": "a",
                "status": "ingested",
                "chunk_count": 2,
                "chunks_embedded": 0,
                "chunks_reused": 0,
                "error_type": None,
                "previous_locator": None,
            },
            {
                "source_id": "b",
                "status": "updated",
                "chunk_count": 3,
                "chunks_embedded": 0,
                "chunks_reused": 0,
                "error_type": None,
                "previous_locator": None,
            },
            {
                "source_id": "c",
                "status": "removed",
                "chunk_count": 0,
                "chunks_embedded": 0,
                "chunks_reused": 0,
                "error_type": None,
                "previous_locator": None,
            },
        ],
    }


def test_oauth_start_redirects() -> None:
    app = create_app()
    app.dependency_overrides[get_github_oauth_start] = (
        lambda: (lambda: "https://github.com/login/oauth/authorize?state=abc")
    )
    client = TestClient(app, follow_redirects=False)
    response = client.get("/api/v1/connectors/github/oauth/start")
    assert response.status_code == 302
    assert response.headers["location"].startswith(
        "https://github.com/login/oauth/authorize"
    )


def test_oauth_callback_redirects_to_hub() -> None:
    app = create_app()
    app.dependency_overrides[get_github_oauth_callback] = (
        lambda: (
            lambda state, code, error: "http://localhost:3000/documents?github=connected"
        )
    )
    client = TestClient(app, follow_redirects=False)
    response = client.get(
        "/api/v1/connectors/github/oauth/callback",
        params={"state": "s", "code": "c"},
    )
    assert response.status_code == 302
    assert "github=connected" in response.headers["location"]


def test_disconnect_returns_204() -> None:
    called = {"n": 0}

    def _disconnect() -> None:
        called["n"] += 1

    app = create_app()
    app.dependency_overrides[get_github_disconnect] = lambda: _disconnect
    client = TestClient(app)
    response = client.delete("/api/v1/connectors/github")
    assert response.status_code == 204
    assert called["n"] == 1


def test_repos_maps_github_connector_error_to_502() -> None:
    app = create_app()

    def failing_list(*, page: int = 1):
        raise GitHubConnectorError("vendor body /secret/token")

    app.dependency_overrides[get_github_repo_list] = lambda: failing_list
    client = TestClient(app)

    response = client.get("/api/v1/connectors/github/repos")

    assert response.status_code == 502
    body = response.json()
    assert body["code"] == "github_request_failed"
    assert body["detail"] == "The GitHub request failed."
    assert "/secret/token" not in body["detail"]
    assert response.headers["content-type"].startswith("application/problem+json")


def test_put_selection_accepts_repositories_payload() -> None:
    from composition.github.models import GitHubRepoTarget, GitHubSelection
    from presentation.http.deps import get_github_selection_write

    captured: dict[str, object] = {}

    def _save(**kwargs):
        captured.update(kwargs)
        repos = kwargs.get("repositories") or ()
        primary = repos[0] if repos else None
        return GitHubSelection(
            owner=primary.owner if primary else kwargs.get("owner"),
            repo=primary.repo if primary else kwargs.get("repo"),
            project_owner=kwargs.get("project_owner"),
            project_number=kwargs.get("project_number"),
            connector_id="c1",
            repositories=tuple(repos),
        )

    app = create_app()
    app.dependency_overrides[get_github_selection_write] = lambda: _save
    client = TestClient(app)
    response = client.put(
        "/api/v1/connectors/github/selection",
        json={
            "repositories": [
                {"owner": "acme", "repo": "web"},
                {"owner": "acme", "repo": "orders"},
            ]
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["owner"] == "acme"
    assert body["repo"] == "web"
    assert [row["repo"] for row in body["repositories"]] == ["web", "orders"]


def test_put_selection_bound_overflow_returns_problem_details() -> None:
    from application.errors import InputRejectedError
    from presentation.http.deps import get_github_selection_write

    def _save(**_kwargs):
        raise InputRejectedError("At most 16 repositories can be selected.")

    app = create_app()
    app.dependency_overrides[get_github_selection_write] = lambda: _save
    client = TestClient(app)
    response = client.put(
        "/api/v1/connectors/github/selection",
        json={
            "repositories": [
                {"owner": "acme", "repo": f"r{i}"} for i in range(17)
            ]
        },
    )
    assert response.status_code in {400, 422}
    body = response.json()
    detail = body.get("detail") or body.get("title") or str(body)
    assert "16" in str(detail)


def test_github_deps_use_caller_workspace_id(monkeypatch) -> None:
    """Guard rename regressions: GitHub deps must read caller.workspace_id."""
    caller = ProjectAccessCaller(
        principal=Principal(user_id="usr_gh", username="gh"),
        workspace_id="ws_trusted",
    )
    settings = cast(
        Settings,
        SimpleNamespace(
            document_catalog=SimpleNamespace(workspace_id="ws_trusted")
        ),
    )
    seen: list[str] = []

    def _capture_workspace(name: str):
        def _fake(*_args, **kwargs):
            seen.append(f"{name}:{kwargs.get('workspace_id')}")
            if name == "status":
                return _status(connected=True)
            if name == "selection":
                from composition import GitHubSelection

                return GitHubSelection(
                    owner=None,
                    repo=None,
                    project_owner=None,
                    project_number=None,
                    connector_id=None,
                    repositories=(),
                )
            if name == "repos":
                from composition import GitHubRepoPage

                return GitHubRepoPage(items=(), has_next=False)
            if name == "projects":
                from composition import GitHubProjectPage

                return GitHubProjectPage(items=(), next_cursor=None)
            return None

        return _fake

    monkeypatch.setattr(http_deps, "github_status", _capture_workspace("status"))
    monkeypatch.setattr(http_deps, "sync_github_oauth", _capture_workspace("sync"))
    monkeypatch.setattr(
        http_deps, "disconnect_github_oauth", _capture_workspace("disconnect")
    )
    monkeypatch.setattr(
        http_deps, "list_github_repositories", _capture_workspace("repos")
    )
    monkeypatch.setattr(
        http_deps, "list_github_projects", _capture_workspace("projects")
    )
    monkeypatch.setattr(
        http_deps, "get_github_selection", _capture_workspace("selection")
    )
    monkeypatch.setattr(
        http_deps, "put_github_selection", _capture_workspace("selection_write")
    )
    monkeypatch.setattr(
        http_deps, "get_document_catalog_for", lambda _ws: object()
    )
    monkeypatch.setattr(
        http_deps, "get_vector_store_for", lambda _ws: object()
    )

    assert http_deps.get_github_status(settings, caller).connected is True
    http_deps.get_github_sync(settings, caller)()
    http_deps.get_github_disconnect(settings, caller)()
    http_deps.get_github_repo_list(settings, caller)()
    http_deps.get_github_project_list(settings, caller)(owner_login="acme")
    http_deps.get_github_selection_read(settings, caller)()
    http_deps.get_github_selection_write(settings, caller)(repositories=[])

    assert seen == [
        "status:ws_trusted",
        "sync:ws_trusted",
        "disconnect:ws_trusted",
        "repos:ws_trusted",
        "projects:ws_trusted",
        "selection:ws_trusted",
        "selection_write:ws_trusted",
    ]
