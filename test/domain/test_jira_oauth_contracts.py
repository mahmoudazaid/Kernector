from __future__ import annotations

import pytest

from domain.errors import DomainValidationError
from domain.jira.oauth import (
    DELETE_GRANT,
    ConnectionStoreDelete,
    JiraOAuthConnection,
    JiraOAuthSite,
    JiraOAuthStateBinding,
)


def _connection(**overrides: object) -> JiraOAuthConnection:
    values: dict[str, object] = {
        "access_token": "jira-access-secret",
        "refresh_token": "jira-refresh-secret",
        "access_token_expires_at": 1_700_000_000.0,
        "account_name": "Ada",
        "site": JiraOAuthSite(
            cloud_id="cloud-acme",
            site_url="https://acme.atlassian.net",
            name="Acme",
        ),
        "project_keys": ("ALPHA", "BETA"),
        "last_synced_at": None,
        "last_sync_new": None,
        "last_sync_updated": None,
        "last_sync_unchanged": None,
        "last_sync_removed": None,
        "last_sync_failed": None,
        "reauthorization_required": False,
        "connector_id": "jira_conn_1",
    }
    values.update(overrides)
    return JiraOAuthConnection(**values)  # type: ignore[arg-type]


def test_connection_dto_has_no_workspace_id_field() -> None:
    connection = _connection()
    assert not hasattr(connection, "workspace_id")
    assert "workspace_id" not in JiraOAuthConnection.__dataclass_fields__


def test_connection_repr_redacts_tokens() -> None:
    text = repr(_connection())
    assert "jira-access-secret" not in text
    assert "jira-refresh-secret" not in text
    assert "***" in text
    assert "Ada" in text
    assert "ALPHA" in text


def test_connection_allows_null_tokens_when_reauthorization_required() -> None:
    connection = _connection(
        access_token=None,
        refresh_token=None,
        reauthorization_required=True,
    )
    assert connection.access_token is None
    assert connection.reauthorization_required is True


def test_connection_rejects_blank_connector_id_when_set() -> None:
    with pytest.raises(DomainValidationError, match="connector_id"):
        _connection(connector_id="   ")


def test_connection_rejects_blank_access_token_when_set() -> None:
    with pytest.raises(DomainValidationError, match="access_token"):
        _connection(access_token="   ")


def test_connection_accepts_long_atlassian_jwt_access_token() -> None:
    token = "a" * 866
    connection = _connection(access_token=token)
    assert connection.access_token == token


def test_delete_grant_sentinel_is_distinct_from_none() -> None:
    assert DELETE_GRANT is not None
    assert isinstance(DELETE_GRANT, ConnectionStoreDelete)


def test_state_binding_requires_user_workspace_and_nonce() -> None:
    with pytest.raises(DomainValidationError, match="nonce"):
        JiraOAuthStateBinding(
            nonce="   ",
            user_id="usr_1",
            workspace_id="ws_1",
            expires_at=1.0,
        )
    with pytest.raises(DomainValidationError, match="user_id"):
        JiraOAuthStateBinding(
            nonce="csrf-nonce",
            user_id="   ",
            workspace_id="ws_1",
            expires_at=1.0,
        )
    with pytest.raises(DomainValidationError, match="workspace_id"):
        JiraOAuthStateBinding(
            nonce="csrf-nonce",
            user_id="usr_1",
            workspace_id="   ",
            expires_at=1.0,
        )


def test_site_requires_cloud_id_and_url() -> None:
    with pytest.raises(DomainValidationError, match="cloud_id"):
        JiraOAuthSite(cloud_id="  ", site_url="https://acme.atlassian.net", name="Acme")
    with pytest.raises(DomainValidationError, match="site_url"):
        JiraOAuthSite(cloud_id="cloud-acme", site_url=" ", name="Acme")
