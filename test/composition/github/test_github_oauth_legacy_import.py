"""Explicit legacy JSON → SQLite import for GitHub OAuth (#449)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from composition.github.connection import (
    _bound_github_connection_store,
    _maybe_import_legacy_github_oauth,
    disconnect_github_oauth,
)
from infrastructure.config import GitHubOAuthSettings, GitHubSettings, load_settings
from infrastructure.connectors.github.oauth import GitHubOAuthConnection
from infrastructure.connectors.github.sql_oauth import SqlGitHubOAuthConnectionStore


def _settings(tmp_path: Path, *, legacy_workspace: str | None = None):
    loaded = load_settings()
    return replace(
        loaded,
        github=GitHubSettings(owner="octo", repo="repo"),
        github_oauth=GitHubOAuthSettings(
            client_id="client-id",
            client_secret="client-secret",
            redirect_uri="http://127.0.0.1:8000/api/v1/connectors/github/oauth/callback",
            frontend_redirect="http://localhost:3000/documents",
            token_path=tmp_path / "github-oauth-connection.json",
            state_path=tmp_path / "github-oauth-state.json",
            state_ttl_seconds=600,
            legacy_import_workspace_id=legacy_workspace,
        ),
    )


def _write_legacy(path: Path, **overrides: object) -> None:
    payload = {
        "access_token": "gho-legacy",
        "refresh_token": "ghr-legacy",
        "account_login": "legacy",
        "owner": "octo",
        "repo": "legacy",
        "project_owner": None,
        "project_number": None,
        "last_synced_at": None,
        "last_sync_new": None,
        "last_sync_updated": None,
        "last_sync_unchanged": None,
        "last_sync_removed": None,
        "last_sync_failed": None,
        "reauthorization_required": False,
        "connector_id": "ghc_legacy",
        "repositories": [{"owner": "octo", "repo": "legacy"}],
    }
    payload.update(overrides)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_without_legacy_import_workspace_json_is_preserved(tmp_path: Path) -> None:
    settings = _settings(tmp_path, legacy_workspace=None)
    _write_legacy(settings.github_oauth.token_path)

    _maybe_import_legacy_github_oauth(settings)

    assert settings.github_oauth.token_path.is_file()
    assert (
        SqlGitHubOAuthConnectionStore(
            settings.github_oauth.token_path.with_suffix(".sqlite")
        ).load("ws_a")
        is None
    )


def test_explicit_legacy_import_is_idempotent_and_unlinks_after_commit(
    tmp_path: Path,
) -> None:
    settings = _settings(tmp_path, legacy_workspace="ws_migrate")
    _write_legacy(settings.github_oauth.token_path)

    _maybe_import_legacy_github_oauth(settings)
    store = SqlGitHubOAuthConnectionStore(
        settings.github_oauth.token_path.with_suffix(".sqlite")
    )
    first = store.load("ws_migrate")
    assert first is not None
    assert first.account_login == "legacy"
    assert not settings.github_oauth.token_path.exists()

    # Re-create JSON with different login; must not overwrite existing row.
    _write_legacy(settings.github_oauth.token_path, account_login="attacker")
    _maybe_import_legacy_github_oauth(settings)
    second = store.load("ws_migrate")
    assert second is not None
    assert second.account_login == "legacy"


def test_malformed_legacy_json_is_preserved(tmp_path: Path) -> None:
    settings = _settings(tmp_path, legacy_workspace="ws_migrate")
    path = settings.github_oauth.token_path
    path.write_text("{not-json", encoding="utf-8")

    _maybe_import_legacy_github_oauth(settings)

    assert path.is_file()
    assert path.read_text(encoding="utf-8") == "{not-json"
    assert (
        SqlGitHubOAuthConnectionStore(path.with_suffix(".sqlite")).load("ws_migrate")
        is None
    )


def test_disconnect_does_not_silently_reimport_without_env(tmp_path: Path) -> None:
    settings = _settings(tmp_path, legacy_workspace=None)
    store = SqlGitHubOAuthConnectionStore(
        settings.github_oauth.token_path.with_suffix(".sqlite")
    )
    store.save(
        "ws_a",
        GitHubOAuthConnection(
            access_token="gho-a",
            refresh_token=None,
            account_login="ada",
            owner="octo",
            repo="a",
            project_owner=None,
            project_number=None,
            last_synced_at=None,
            last_sync_new=None,
            last_sync_updated=None,
            last_sync_unchanged=None,
            last_sync_removed=None,
            last_sync_failed=None,
            reauthorization_required=False,
            connector_id="ghc_a",
        ),
    )
    _write_legacy(settings.github_oauth.token_path, account_login="legacy")

    class _Gateway:
        def revoke(self, token: str) -> None:
            return None

    disconnect_github_oauth(
        settings,
        workspace_id="ws_a",
        connection_store=store,
        gateway=_Gateway(),
    )
    assert store.load("ws_a") is None
    # Opportunistic bind still must not import without explicit workspace.
    bound = _bound_github_connection_store(settings, workspace_id="ws_a")
    assert bound.load() is None
    assert settings.github_oauth.token_path.is_file()
