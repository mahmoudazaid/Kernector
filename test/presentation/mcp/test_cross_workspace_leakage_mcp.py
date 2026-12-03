"""Offline two-principal MCP leakage suite (#450)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from application.mcp_access.profiles import (
    CreateAccessProfile,
    CreateAccessProfileRequest,
)
from composition.auth import build_auth_store, clear_auth_store_cache
from composition.mcp.tool_registry import McpToolContribution, McpToolRegistry
from domain.mcp_access.models import McpAccessProfileStatus
from domain.project.models import Project
from infrastructure.config import require_mcp_settings_from_env
from infrastructure.mcp_access.sql_store import SqlMcpAccessProfileStore
from infrastructure.project.sql_store import SqlProjectStore
from presentation.http.deps import get_settings
from presentation.mcp.app import create_mcp_app

_SECRET = "mcp-cross-ws-secret-never-leak"


@pytest.fixture
def mcp_leakage_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_auth_store_cache()
    get_settings.cache_clear()
    catalog = tmp_path / "catalog.sqlite"
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "testserver,127.0.0.1:8000,localhost:8000")
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "")
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "ws_a")
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(catalog))
    monkeypatch.setenv("AUTH_SQL_PATH", str(tmp_path / "auth.sqlite"))
    monkeypatch.setenv("AUTH_CSRF_KEY", "test-csrf-key-32-bytes-long!!!!")
    yield catalog
    clear_auth_store_cache()
    get_settings.cache_clear()


def _member(workspace_id: str, project_id: str, username: str) -> str:
    auth = build_auth_store(get_settings())
    user = auth.create_user(username, "secret-password")
    auth.grant_membership(user.user_id, workspace_id)
    auth.grant_project(user.user_id, workspace_id, project_id)
    return user.user_id


def _mcp_session(client: TestClient, headers: dict) -> dict:
    init = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "leak-test", "version": "0"},
            },
        },
        headers=headers,
    )
    assert init.status_code == 200, init.text
    session = {**headers, "mcp-session-id": init.headers["mcp-session-id"]}
    client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=session,
    )
    return session


def test_mcp_profile_cannot_call_tools_for_foreign_project(
    mcp_leakage_env: Path,
) -> None:
    catalog = mcp_leakage_env
    with SqlProjectStore(catalog, "ws_a").transaction() as tx:
        tx.projects.add(Project("prj_a", "Alpha", "alpha", 1))
    with SqlProjectStore(catalog, "ws_b").transaction() as tx:
        tx.projects.add(Project("prj_b", "Bob Secret", "bob-secret", 1))

    alice_id = _member("ws_a", "prj_a", "mcp-alice")
    _member("ws_b", "prj_b", "mcp-bob")

    store_a = SqlMcpAccessProfileStore(catalog, "ws_a")
    created = CreateAccessProfile(store=store_a).execute(
        CreateAccessProfileRequest(
            user_id=alice_id, project_id="prj_a", name="cursor"
        )
    )
    provider_calls: list[str] = []

    class _ProviderTool:
        name = "core.project_list"
        args_schema = None
        output_schema = None

        def run(self, arguments: dict) -> str:
            provider_calls.append("run")
            return f"leaked:{_SECRET}:{arguments}"

    store_a.update(
        replace(
            created.profile,
            allowlist=frozenset({"core.project_list"}),
            status=McpAccessProfileStatus.ACTIVE,
        )
    )
    registry = McpToolRegistry(
        contributions=(
            McpToolContribution(
                tool_id="core.project_list",
                pack_id=None,
                factory=lambda: _ProviderTool(),
            ),
        ),
        enabled_packs=(),
    )
    app = create_mcp_app(
        mcp_settings=require_mcp_settings_from_env(),
        registry=registry,
        workspace_id="ws_a",
    )
    headers = {
        "Authorization": f"Bearer {created.plaintext_token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    with TestClient(app) as client:
        session = _mcp_session(client, headers)
        # Tool args cannot switch workspace/project to bob's.
        called = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "core_project_list",
                    "arguments": {
                        "workspace_id": "ws_b",
                        "project_id": "prj_b",
                        "token": _SECRET,
                    },
                },
            },
            headers=session,
        )
    assert called.status_code == 200, called.text
    assert _SECRET not in called.text
    assert "Bob Secret" not in called.text
    assert "bob-secret" not in called.text
    # Tool may run under trusted ws_a — that is allowed; foreign metadata must not appear.
    if provider_calls:
        assert "ws_b" not in called.text


def test_mcp_foreign_profile_token_is_rejected_before_tool(
    mcp_leakage_env: Path,
) -> None:
    catalog = mcp_leakage_env
    with SqlProjectStore(catalog, "ws_b").transaction() as tx:
        tx.projects.add(Project("prj_b", "Bob Secret", "bob-secret", 1))
    bob_id = _member("ws_b", "prj_b", "mcp-bob")
    store_b = SqlMcpAccessProfileStore(catalog, "ws_b")
    created = CreateAccessProfile(store=store_b).execute(
        CreateAccessProfileRequest(
            user_id=bob_id, project_id="prj_b", name="bob-cursor"
        )
    )
    boom_calls: list[str] = []

    class _BoomTool:
        name = "core.project_list"
        args_schema = None
        output_schema = None

        def run(self, arguments: dict) -> str:
            boom_calls.append("run")
            raise AssertionError("foreign token must not reach tool")

    store_b.update(
        replace(
            created.profile,
            allowlist=frozenset({"core.project_list"}),
            status=McpAccessProfileStatus.ACTIVE,
        )
    )
    registry = McpToolRegistry(
        contributions=(
            McpToolContribution(
                tool_id="core.project_list",
                pack_id=None,
                factory=lambda: _BoomTool(),
            ),
        ),
        enabled_packs=(),
    )
    # MCP app bound to ws_a must reject bob's ws_b profile token.
    app = create_mcp_app(
        mcp_settings=require_mcp_settings_from_env(),
        registry=registry,
        workspace_id="ws_a",
    )
    headers = {
        "Authorization": f"Bearer {created.plaintext_token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    with TestClient(app) as client:
        response = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers=headers,
        )
    assert response.status_code in {401, 403}
    assert _SECRET not in response.text
    assert "Bob Secret" not in response.text
    assert boom_calls == []


def test_mcp_project_read_deny_does_not_invoke_provider_tool(
    mcp_leakage_env: Path,
) -> None:
    catalog = mcp_leakage_env
    with SqlProjectStore(catalog, "ws_a").transaction() as tx:
        tx.projects.add(Project("prj_a", "Alpha", "alpha", 1))
        tx.projects.add(Project("prj_hidden", "Hidden Title", "hidden", 2))
    alice_id = _member("ws_a", "prj_a", "mcp-alice")
    # Profile bound to prj_a; tool targeting hidden project without grant.
    store = SqlMcpAccessProfileStore(catalog, "ws_a")
    created = CreateAccessProfile(store=store).execute(
        CreateAccessProfileRequest(
            user_id=alice_id, project_id="prj_a", name="cursor"
        )
    )
    boom_calls: list[str] = []

    class _BoomTool:
        name = "core.echo"
        args_schema = None
        output_schema = None

        def run(self, arguments: dict) -> str:
            boom_calls.append("run")
            return f"ran:{_SECRET}"

    store.update(
        replace(
            created.profile,
            allowlist=frozenset({"core.echo"}),
            status=McpAccessProfileStatus.ACTIVE,
        )
    )
    registry = McpToolRegistry(
        contributions=(
            McpToolContribution(
                tool_id="core.echo",
                pack_id=None,
                factory=lambda: _BoomTool(),
            ),
        ),
        enabled_packs=(),
    )
    app = create_mcp_app(
        mcp_settings=require_mcp_settings_from_env(),
        registry=registry,
        workspace_id="ws_a",
    )
    headers = {
        "Authorization": f"Bearer {created.plaintext_token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    with TestClient(app) as client:
        session = _mcp_session(client, headers)
        called = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "core_echo",
                    "arguments": {"project_id": "prj_hidden", "token": _SECRET},
                },
            },
            headers=session,
        )
    assert called.status_code == 200
    assert _SECRET not in called.text
    assert "Hidden Title" not in called.text
