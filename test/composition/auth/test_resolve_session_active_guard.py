"""resolve_session rejects non-active users (#454)."""

from __future__ import annotations

from pathlib import Path

from composition.auth import resolve_session
from infrastructure.auth.sql_store import SqlAuthStore
from infrastructure.config import AuthSettings


def _auth_settings(tmp_path: Path) -> AuthSettings:
    return AuthSettings(
        sql_path=tmp_path / "auth.sqlite",
        csrf_key=b"test-csrf-key-32-bytes-long!!!!",
        trusted_origins=(),
        session_ttl_seconds=3600,
        login_max_failures=5,
        login_lockout_seconds=60,
    )


def test_resolve_session_returns_none_for_disabled_user(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    user = store.create_user("alice", "secret-password")
    session_id, _ = store.create_session(user.user_id, ttl_seconds=3600)
    settings = _auth_settings(tmp_path)

    assert resolve_session(store, settings, session_id) is not None

    store.disable_user(user.user_id)
    # Session row still present — cutoff is status guard, not revoke-only.
    assert store.get_session(session_id) is not None
    assert resolve_session(store, settings, session_id) is None


def test_resolve_session_returns_none_when_user_missing(tmp_path: Path) -> None:
    store = SqlAuthStore(tmp_path / "auth.sqlite")
    user = store.create_user("alice", "secret-password")
    session_id, _ = store.create_session(user.user_id, ttl_seconds=3600)
    store.delete_user(user.user_id)
    settings = _auth_settings(tmp_path)

    assert resolve_session(store, settings, session_id) is None
