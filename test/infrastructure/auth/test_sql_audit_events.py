"""SQLite workspace audit event isolation (#450)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from composition.auth.audit_store import build_audit_event_store
from domain.auth.audit import make_audit_event
from infrastructure.auth.sql_audit_store import SqlAuditEventStore
from infrastructure.auth.sql_store import SqlAuthStore
from infrastructure.config import load_settings


def _auth_db(tmp_path: Path) -> Path:
    path = tmp_path / "auth.sqlite"
    # Ensure migrations (including 006) are applied.
    SqlAuthStore(path)
    return path


def test_append_and_list_are_workspace_scoped(tmp_path: Path) -> None:
    store = SqlAuditEventStore(_auth_db(tmp_path))
    event_a = make_audit_event(
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="connector.oauth.callback",
        resource_kind="connector",
        resource_id="jira_cloud",
        outcome="allowed",
        occurred_at="2026-12-03T12:00:00+00:00",
    )
    event_b = make_audit_event(
        actor_user_id="user_b",
        workspace_id="ws_b",
        action="connector.oauth.callback",
        resource_kind="connector",
        resource_id="jira_cloud",
        outcome="allowed",
        occurred_at="2026-12-03T12:00:01+00:00",
    )
    store.append(event_a)
    store.append(event_b)

    listed_a = store.list_for_workspace("ws_a")
    listed_b = store.list_for_workspace("ws_b")
    assert [e.event_id for e in listed_a] == [event_a.event_id]
    assert [e.workspace_id for e in listed_a] == ["ws_a"]
    assert [e.event_id for e in listed_b] == [event_b.event_id]
    assert store.list_for_workspace("ws_missing") == ()


def test_list_orders_newest_first_with_insertion_tiebreak(tmp_path: Path) -> None:
    store = SqlAuditEventStore(_auth_db(tmp_path))
    same_ts = "2026-12-03T12:00:00+00:00"
    first = make_audit_event(
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="authz.deny",
        resource_kind="project",
        resource_id=None,
        outcome="denied",
        occurred_at=same_ts,
    )
    second = make_audit_event(
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="catalog.deny",
        resource_kind="document",
        resource_id=None,
        outcome="denied",
        occurred_at=same_ts,
    )
    older = make_audit_event(
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="retrieval.deny",
        resource_kind="document",
        resource_id=None,
        outcome="denied",
        occurred_at="2026-12-03T11:00:00+00:00",
    )
    store.append(first)
    store.append(second)
    store.append(older)
    listed = store.list_for_workspace("ws_a")
    assert [e.event_id for e in listed] == [
        second.event_id,
        first.event_id,
        older.event_id,
    ]


def test_list_respects_limit(tmp_path: Path) -> None:
    store = SqlAuditEventStore(_auth_db(tmp_path))
    for index in range(5):
        store.append(
            make_audit_event(
                actor_user_id="user_a",
                workspace_id="ws_a",
                action="authz.deny",
                resource_kind="workspace",
                resource_id=None,
                outcome="denied",
                occurred_at=f"2026-12-03T12:00:0{index}+00:00",
            )
        )
    assert len(store.list_for_workspace("ws_a", limit=2)) == 2


def test_build_audit_event_store_uses_auth_sql_path(tmp_path: Path) -> None:
    path = _auth_db(tmp_path)
    settings = load_settings()
    wired = replace(settings, auth=replace(settings.auth, sql_path=path))
    store = build_audit_event_store(wired)
    event = make_audit_event(
        actor_user_id="user_a",
        workspace_id="ws_a",
        action="mcp.deny",
        resource_kind="mcp_tool",
        resource_id="search",
        outcome="denied",
        occurred_at="2026-12-03T12:00:00+00:00",
    )
    store.append(event)
    assert store.list_for_workspace("ws_a")[0].event_id == event.event_id
