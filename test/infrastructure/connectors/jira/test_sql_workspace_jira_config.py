"""SQLite workspace Jira configuration store (#567)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from domain.jira.workspace_config import WorkspaceJiraConfig
from infrastructure.catalog._connection import BUSY_TIMEOUT_MS, set_journal_mode
from domain.jira.ports import WorkspaceJiraConfigVersionConflictError
from infrastructure.connectors.jira.sql_workspace_config import (
    SqlWorkspaceJiraConfigStore,
)


def _cloud(workspace_id: str = "ws_a", *, version: int = 0) -> WorkspaceJiraConfig:
    return WorkspaceJiraConfig(
        workspace_id=workspace_id,
        edition="cloud",
        base_url=None,
        url_provenance=None,
        version=version,
    )


def _dc(
    workspace_id: str = "ws_a",
    *,
    base_url: str = "https://jira.example.com",
    provenance: str | None = "hub_admin",
    version: int = 0,
) -> WorkspaceJiraConfig:
    return WorkspaceJiraConfig(
        workspace_id=workspace_id,
        edition="data_center",
        base_url=base_url,
        url_provenance=provenance,  # type: ignore[arg-type]
        version=version,
    )


def _raw_connection(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    set_journal_mode(connection)
    return connection


def test_get_returns_none_when_absent(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    assert store.get("ws_a") is None


def test_save_then_get_returns_cloud_configuration(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    saved = store.save(_cloud(), expected_version=0)
    loaded = store.get("ws_a")
    assert saved.edition == "cloud"
    assert saved.version == 1
    assert loaded == saved


def test_save_then_get_returns_data_center_configuration(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    saved = store.save(_dc(base_url="https://jira.example.com/"), expected_version=0)
    loaded = store.get("ws_a")
    assert saved.edition == "data_center"
    assert saved.base_url == "https://jira.example.com"
    assert saved.url_provenance == "hub_admin"
    assert saved.version == 1
    assert loaded == saved


def test_configurations_are_isolated_per_workspace(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.save(_cloud("ws_a"), expected_version=0)
    store.save(_dc("ws_b"), expected_version=0)
    assert store.get("ws_a") == _cloud("ws_a", version=1)
    assert store.get("ws_b") == _dc("ws_b", version=1)


def test_create_rejects_non_zero_expected_version_when_absent(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    with pytest.raises(WorkspaceJiraConfigVersionConflictError, match="absent"):
        store.save(_cloud(), expected_version=1)
    assert store.get("ws_a") is None


def test_update_increments_version_on_matching_cas(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    created = store.save(_cloud(), expected_version=0)
    assert created.version == 1
    updated = store.save(_dc(), expected_version=1)
    assert updated.edition == "data_center"
    assert updated.version == 2
    assert store.get("ws_a") == updated


def test_second_create_with_expected_version_zero_conflicts(tmp_path: Path) -> None:
    """Version 0 means absent; a created row starts at 1 so races cannot overwrite."""
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    first = store.save(_cloud(), expected_version=0)
    assert first.version == 1
    with pytest.raises(WorkspaceJiraConfigVersionConflictError, match="found 1"):
        store.save(_dc(), expected_version=0)
    loaded = store.get("ws_a")
    assert loaded is not None
    assert loaded.edition == "cloud"
    assert loaded.version == 1


def test_update_rejects_stale_expected_version(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.save(_cloud(), expected_version=0)
    store.save(_dc(), expected_version=1)
    with pytest.raises(WorkspaceJiraConfigVersionConflictError, match="found 2"):
        store.save(_cloud(version=99), expected_version=0)
    loaded = store.get("ws_a")
    assert loaded is not None
    assert loaded.edition == "data_center"
    assert loaded.version == 2


def test_delete_removes_configuration(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.save(_cloud(), expected_version=0)
    assert store.delete("ws_a") is True
    assert store.get("ws_a") is None
    assert store.delete("ws_a") is False


def test_legacy_http_grandfathered_url_persists(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    saved = store.save(
        _dc(
            base_url="http://legacy.jira.example.com/",
            provenance="legacy_http_grandfathered",
        ),
        expected_version=0,
    )
    loaded = store.get("ws_a")
    assert saved.base_url == "http://legacy.jira.example.com"
    assert saved.url_provenance == "legacy_http_grandfathered"
    assert loaded == saved


def test_schema_checks_reject_invalid_rows(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    SqlWorkspaceJiraConfigStore(path)  # apply migrations
    connection = _raw_connection(path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO workspace_jira_configuration ("
                "workspace_id, edition, base_url, url_provenance, version, "
                "created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "ws_bad_cloud",
                    "cloud",
                    "https://jira.example.com",
                    None,
                    0,
                    "t",
                    "t",
                ),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO workspace_jira_configuration ("
                "workspace_id, edition, base_url, url_provenance, version, "
                "created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "ws_bad_prov",
                    "data_center",
                    "https://jira.example.com",
                    "not_a_provenance",
                    0,
                    "t",
                    "t",
                ),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO workspace_jira_configuration ("
                "workspace_id, edition, base_url, url_provenance, version, "
                "created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "ws_bad_gf",
                    "data_center",
                    "https://jira.example.com",
                    "legacy_http_grandfathered",
                    0,
                    "t",
                    "t",
                ),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO workspace_jira_configuration ("
                "workspace_id, edition, base_url, url_provenance, version, "
                "created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ws_neg_ver", "cloud", None, None, -1, "t", "t"),
            )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO workspace_jira_configuration ("
                "workspace_id, edition, base_url, url_provenance, version, "
                "created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ws_a", "cloud", None, None, 0, "t", "t"),
            )
            connection.execute(
                "INSERT INTO workspace_jira_configuration ("
                "workspace_id, edition, base_url, url_provenance, version, "
                "created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("ws_a", "cloud", None, None, 0, "t", "t"),
            )
    finally:
        connection.close()


def test_backfill_marker_starts_incomplete(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    assert store.is_backfill_completed() is False


def test_seed_configs_marks_complete_and_skips_existing(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.save(_cloud("ws_existing"), expected_version=0)
    store.seed_configs_and_mark_completed(
        (
            _cloud("ws_existing", version=0),
            _dc("ws_new", provenance="env_backfill"),
        )
    )
    assert store.is_backfill_completed() is True
    existing = store.get("ws_existing")
    assert existing is not None
    assert existing.edition == "cloud"
    seeded = store.get("ws_new")
    assert seeded is not None
    assert seeded.edition == "data_center"
    assert seeded.url_provenance == "env_backfill"
    assert seeded.version == 1
    assert existing.version == 1


def test_seed_after_completion_is_noop(tmp_path: Path) -> None:
    store = SqlWorkspaceJiraConfigStore(tmp_path / "catalog.sqlite")
    store.seed_configs_and_mark_completed((_cloud("ws_a"),))
    store.seed_configs_and_mark_completed((_dc("ws_b"),))
    assert store.get("ws_a") is not None
    assert store.get("ws_b") is None
    assert store.is_backfill_completed() is True


def test_discover_workspace_ids_from_catalog_tables(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlWorkspaceJiraConfigStore(path)
    connection = _raw_connection(path)
    try:
        connection.execute(
            "INSERT INTO jira_oauth_grants ("
            "workspace_id, connector_id, access_token, refresh_token, "
            "access_token_expires_at, account_name, site_cloud_id, site_url, "
            "site_name, project_keys_json"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "ws_grant",
                "jira",
                "tok",
                "ref",
                0.0,
                "Ada",
                "cloud-1",
                "https://example.atlassian.net",
                "Example",
                "[]",
            ),
        )
        connection.execute(
            "INSERT INTO catalog_documents ("
            "workspace_id, source_id, source_type, file_name, status, "
            "created_at, updated_at, chunk_count"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("ws_doc", "src-1", "jira", "ENG-1.md", "ready", "t", "t", 0),
        )
        connection.commit()
    finally:
        connection.close()
    store.save(_cloud("ws_cfg"), expected_version=0)
    assert store.discover_workspace_ids() == frozenset(
        {"ws_grant", "ws_doc", "ws_cfg"}
    )
