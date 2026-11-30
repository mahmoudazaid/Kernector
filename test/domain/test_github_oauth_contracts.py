from __future__ import annotations

import pytest

from domain.errors import DomainValidationError
from domain.github.oauth import (
    DELETE_GRANT,
    ConnectionStoreDelete,
    GitHubOAuthConnection,
    GitHubOAuthStateBinding,
)


def _connection(**overrides: object) -> GitHubOAuthConnection:
    values: dict[str, object] = {
        "access_token": "gho-access-secret",
        "refresh_token": "ghr-refresh-secret",
        "account_login": "ada",
        "owner": "octo",
        "repo": "repo",
        "project_owner": "octo",
        "project_number": 7,
        "last_synced_at": None,
        "last_sync_new": None,
        "last_sync_updated": None,
        "last_sync_unchanged": None,
        "last_sync_removed": None,
        "last_sync_failed": None,
        "reauthorization_required": False,
        "connector_id": "ghc_1",
        "repositories": ({"owner": "octo", "repo": "repo"},),
    }
    values.update(overrides)
    return GitHubOAuthConnection(**values)  # type: ignore[arg-type]


def test_connection_dto_has_no_workspace_id_field() -> None:
    connection = _connection()
    assert not hasattr(connection, "workspace_id")
    assert "workspace_id" not in GitHubOAuthConnection.__dataclass_fields__


def test_connection_repr_redacts_tokens() -> None:
    text = repr(_connection())
    assert "gho-access-secret" not in text
    assert "ghr-refresh-secret" not in text
    assert "***" in text
    assert "ada" in text


def test_connection_rejects_blank_access_token() -> None:
    with pytest.raises(DomainValidationError, match="access_token"):
        _connection(access_token="   ")


def test_delete_grant_sentinel_is_distinct_from_none() -> None:
    assert DELETE_GRANT is not None
    assert isinstance(DELETE_GRANT, ConnectionStoreDelete)


def test_state_binding_requires_user_and_workspace() -> None:
    with pytest.raises(DomainValidationError, match="user_id"):
        GitHubOAuthStateBinding(
            token="csrf-token",
            user_id="   ",
            workspace_id="ws_1",
            expires_at=1.0,
        )
    with pytest.raises(DomainValidationError, match="workspace_id"):
        GitHubOAuthStateBinding(
            token="csrf-token",
            user_id="usr_1",
            workspace_id="   ",
            expires_at=1.0,
        )
