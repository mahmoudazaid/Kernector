"""#583 Seam 4–5: registry create + lifecycle audit."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from domain.auth.models import WorkspaceRecord
from domain.auth.workspace_lifecycle_audit import (
    WorkspaceLifecycleAuditEvent,
    new_workspace_lifecycle_event_id,
)
from domain.auth.workspace_validation import DuplicateWorkspaceError
from infrastructure.auth.errors import AuthStoreError
from infrastructure.auth.sql_store import SqlAuthStore


def _store(tmp_path: Path) -> SqlAuthStore:
    return SqlAuthStore(tmp_path / "auth.sqlite")


def test_create_workspace_inserts_row_scheme_and_success_audit(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    creator = store.create_user("creator", "secret-a")

    record = store.create_workspace(
        "ws_new",
        "New Space",
        created_by_user_id=creator.user_id,
    )
    assert record == WorkspaceRecord(
        workspace_id="ws_new",
        name="New Space",
        lifecycle="active",
        created_by_user_id=creator.user_id,
    )
    assert store.get_workspace("ws_new") == record

    with sqlite3.connect(tmp_path / "auth.sqlite") as connection:
        scheme = connection.execute(
            "SELECT scheme_id FROM auth_workspace_active_schemes "
            "WHERE workspace_id = ?",
            ("ws_new",),
        ).fetchone()
        assert scheme is not None
        assert scheme[0] == "scheme_default_v1"

        audit = connection.execute(
            "SELECT actor_user_id, action, workspace_id, outcome, detail_code "
            "FROM auth_workspace_lifecycle_audit "
            "WHERE workspace_id = ?",
            ("ws_new",),
        ).fetchone()
        assert audit == (
            creator.user_id,
            "workspace.create",
            "ws_new",
            "succeeded",
            None,
        )

    memberships = store.list_memberships(creator.user_id)
    assert all(m.workspace_id != "ws_new" for m in memberships)


def test_create_workspace_duplicate_id_raises_without_extra_audit(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    creator = store.create_user("creator", "secret-a")
    store.create_workspace(
        "ws_dup", "First", created_by_user_id=creator.user_id
    )
    with pytest.raises(DuplicateWorkspaceError):
        store.create_workspace(
            "ws_dup", "Second", created_by_user_id=creator.user_id
        )

    with sqlite3.connect(tmp_path / "auth.sqlite") as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM auth_workspace_lifecycle_audit "
            "WHERE workspace_id = ?",
            ("ws_dup",),
        ).fetchone()
        assert count == (1,)
        name = connection.execute(
            "SELECT name FROM auth_workspaces WHERE workspace_id = ?",
            ("ws_dup",),
        ).fetchone()
        assert name == ("First",)


def test_append_lifecycle_audit_allows_null_workspace_id(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    actor = store.create_user("actor", "secret-a")
    event = WorkspaceLifecycleAuditEvent(
        event_id=new_workspace_lifecycle_event_id(),
        occurred_at="2026-01-01T00:00:00+00:00",
        actor_user_id=actor.user_id,
        action="workspace.create",
        workspace_id=None,
        outcome="denied",
        detail_code="forbidden",
    )
    store.append_workspace_lifecycle_audit(event)

    with sqlite3.connect(tmp_path / "auth.sqlite") as connection:
        row = connection.execute(
            "SELECT workspace_id, outcome, detail_code "
            "FROM auth_workspace_lifecycle_audit WHERE event_id = ?",
            (event.event_id,),
        ).fetchone()
        assert row == (None, "denied", "forbidden")


def test_append_lifecycle_audit_rejects_blank_event_id(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    with pytest.raises(AuthStoreError, match="event_id"):
        store.append_workspace_lifecycle_audit(
            WorkspaceLifecycleAuditEvent(
                event_id="  ",
                occurred_at="2026-01-01T00:00:00+00:00",
                actor_user_id="u1",
                action="workspace.create",
                workspace_id=None,
                outcome="denied",
                detail_code="forbidden",
            )
        )
