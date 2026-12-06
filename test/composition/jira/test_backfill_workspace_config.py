"""Composition wiring for Hub Jira env → workspace config backfill (#567)."""

from __future__ import annotations

from pathlib import Path

from composition.auth import clear_auth_store_cache
from composition.jira.backfill_workspace_config import (
    jira_env_backfill_input_from_settings,
)
from infrastructure.auth.sql_store import SqlAuthStore
from infrastructure.config import load_settings


def test_backfill_extra_ids_include_auth_membership_workspaces(
    tmp_path: Path, monkeypatch
) -> None:
    clear_auth_store_cache()
    auth_path = tmp_path / "auth.sqlite"
    catalog_path = tmp_path / "catalog.sqlite"
    monkeypatch.setenv("AUTH_SQL_PATH", str(auth_path))
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(catalog_path))
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "catalog_owner")
    monkeypatch.setenv("JIRA_OAUTH_CLIENT_ID", "client")
    monkeypatch.setenv("JIRA_OAUTH_CLIENT_SECRET", "secret")
    monkeypatch.delenv("JIRA_DC_BASE_URL", raising=False)

    auth = SqlAuthStore(auth_path)
    user = auth.create_user("alice", "secret-password")
    auth.grant_membership(user.user_id, "ws_members_only", role="member")

    settings = load_settings()
    source = jira_env_backfill_input_from_settings(settings)

    assert source.edition == "cloud"
    assert "catalog_owner" in source.extra_workspace_ids
    assert "ws_members_only" in source.extra_workspace_ids

    clear_auth_store_cache()
