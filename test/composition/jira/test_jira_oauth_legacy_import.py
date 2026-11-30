"""Legacy JSON → catalog SQLite import for Jira Cloud OAuth (#451)."""

from __future__ import annotations

import json
from pathlib import Path

from composition.jira.cloud import (
    _bound_jira_grant_store,
    _maybe_import_legacy_jira_oauth,
    disconnect_jira_oauth,
)
from infrastructure.connectors.jira.sql_oauth import SqlJiraOAuthGrantStore
from test.composition.jira.jira_fakes import connection, jira_settings
from infrastructure.config import load_settings


def _write_legacy(path: Path, **overrides: object) -> None:
    payload = {
        "access_token": "jira-legacy-access",
        "refresh_token": "jira-legacy-refresh",
        "access_token_expires_at": 4_000_000_000.0,
        "account_name": "Legacy",
        "site": {
            "cloud_id": "cloud-legacy",
            "site_url": "https://legacy.atlassian.net",
            "name": "Legacy",
        },
        "project_keys": ["ENG"],
        "last_synced_at": None,
        "last_sync_new": None,
        "last_sync_updated": None,
        "last_sync_unchanged": None,
        "last_sync_removed": None,
        "last_sync_failed": None,
        "reauthorization_required": False,
        "connector_id": "jira_legacy",
    }
    payload.update(overrides)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_legacy_import_is_idempotent_and_renames_after_commit(tmp_path: Path) -> None:
    settings = jira_settings(load_settings(), tmp_path)
    legacy = settings.jira_oauth.token_path
    _write_legacy(legacy)

    _maybe_import_legacy_jira_oauth(settings)
    store = SqlJiraOAuthGrantStore(settings.document_catalog.sql_path)
    first = store.load("ws_a")
    assert first is not None
    assert first.account_name == "Legacy"
    assert first.connector_id == "jira_legacy"
    imported = Path(str(legacy) + ".imported")
    assert imported.is_file()
    assert not legacy.exists()

    _write_legacy(legacy, account_name="attacker")
    _maybe_import_legacy_jira_oauth(settings)
    second = store.load("ws_a")
    assert second is not None
    assert second.account_name == "Legacy"


def test_malformed_legacy_json_is_preserved_and_requires_reconnect(
    tmp_path: Path,
) -> None:
    settings = jira_settings(load_settings(), tmp_path)
    path = settings.jira_oauth.token_path
    path.write_text("{not-json", encoding="utf-8")

    _maybe_import_legacy_jira_oauth(settings)

    assert path.is_file()
    assert path.read_text(encoding="utf-8") == "{not-json"
    assert (
        SqlJiraOAuthGrantStore(settings.document_catalog.sql_path).load("ws_a") is None
    )


def test_empty_legacy_grant_is_preserved(tmp_path: Path) -> None:
    settings = jira_settings(load_settings(), tmp_path)
    path = settings.jira_oauth.token_path
    path.write_text("{}", encoding="utf-8")

    _maybe_import_legacy_jira_oauth(settings)

    assert path.is_file()
    assert (
        SqlJiraOAuthGrantStore(settings.document_catalog.sql_path).load("ws_a") is None
    )


def test_disconnect_does_not_reimport_renamed_legacy(tmp_path: Path) -> None:
    settings = jira_settings(load_settings(), tmp_path)
    store = _bound_jira_grant_store(settings, workspace_id="ws_a")
    store.save(connection(account_name="current"))
    legacy = settings.jira_oauth.token_path
    _write_legacy(legacy)
    imported = Path(str(legacy) + ".imported")
    legacy.rename(imported)

    disconnect_jira_oauth(settings, workspace_id="ws_a", connection_store=store)
    _maybe_import_legacy_jira_oauth(settings)

    assert store.load() is None
    assert imported.is_file()
