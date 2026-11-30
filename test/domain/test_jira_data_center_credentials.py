"""Domain contracts for workspace-scoped Jira Data Center Hub credentials (#452)."""

from __future__ import annotations

import pytest

from domain.errors import DomainValidationError
from domain.jira.data_center_credentials import (
    DELETE_GRANT,
    ConnectionStoreDelete,
    JiraDataCenterCredential,
    JiraDataCenterCredentialReveal,
    JiraDataCenterCredentialSecrets,
    JiraDataCenterCredentialView,
    JiraDataCenterOAuthStateBinding,
    JiraDataCenterSite,
)


def _credential(**overrides: object) -> JiraDataCenterCredential:
    values: dict[str, object] = {
        "credential_type": "oauth",
        "configured_instance_id": "url-abc123def4567890",
        "connector_id": "jira_dc_conn_1",
        "access_token": "dc-access-secret",
        "refresh_token": "dc-refresh-secret",
        "pat": None,
        "access_token_expires_at": 1_700_000_000.0,
        "account_name": "Ada",
        "site": JiraDataCenterSite(
            instance_id="live-server-id",
            site_url="https://jira.example.com",
            name="Example DC",
        ),
        "project_keys": ("ALPHA", "BETA"),
        "last_synced_at": None,
        "last_sync_new": None,
        "last_sync_updated": None,
        "last_sync_unchanged": None,
        "last_sync_removed": None,
        "last_sync_failed": None,
        "reauthorization_required": False,
    }
    values.update(overrides)
    return JiraDataCenterCredential(**values)  # type: ignore[arg-type]


def test_credential_dto_has_no_workspace_id_field() -> None:
    credential = _credential()
    assert not hasattr(credential, "workspace_id")
    assert "workspace_id" not in JiraDataCenterCredential.__dataclass_fields__


def test_credential_repr_redacts_oauth_and_pat_secrets() -> None:
    text = repr(
        _credential(
            credential_type="pat",
            access_token=None,
            refresh_token=None,
            pat="pat-super-secret",
        )
    )
    assert "pat-super-secret" not in text
    assert "dc-access-secret" not in text
    assert "dc-refresh-secret" not in text
    assert "***" in text
    assert "Ada" in text


def test_public_view_omits_all_secrets() -> None:
    view = _credential(
        credential_type="pat",
        access_token=None,
        refresh_token=None,
        pat="pat-super-secret",
    ).public_view()
    assert isinstance(view, JiraDataCenterCredentialView)
    assert not hasattr(view, "pat")
    assert not hasattr(view, "access_token")
    assert not hasattr(view, "refresh_token")
    assert "pat" not in JiraDataCenterCredentialView.__dataclass_fields__
    assert view.credential_type == "pat"
    assert view.has_secret is True
    assert "pat-super-secret" not in repr(view)


def test_secrets_reveal_returns_plaintext_for_composition() -> None:
    secrets = _credential(pat=None).secrets()
    assert isinstance(secrets, JiraDataCenterCredentialSecrets)
    assert secrets.access_token == "dc-access-secret"
    assert secrets.refresh_token == "dc-refresh-secret"
    assert secrets.pat is None
    assert "dc-access-secret" not in repr(secrets)


def test_pat_credential_requires_pat_and_forbids_oauth_tokens() -> None:
    with pytest.raises(DomainValidationError, match="pat"):
        _credential(
            credential_type="pat",
            access_token=None,
            refresh_token=None,
            pat=None,
            reauthorization_required=False,
        )
    with pytest.raises(DomainValidationError, match="access_token"):
        _credential(
            credential_type="pat",
            access_token="should-not",
            refresh_token=None,
            pat="pat-token",
        )


def test_oauth_credential_allows_null_tokens_when_reauthorization_required() -> None:
    credential = _credential(
        access_token=None,
        refresh_token=None,
        reauthorization_required=True,
    )
    assert credential.access_token is None
    assert credential.public_view().reauthorization_required is True
    assert credential.public_view().has_secret is False


def test_credential_rejects_blank_configured_instance_id() -> None:
    with pytest.raises(DomainValidationError, match="configured_instance_id"):
        _credential(configured_instance_id="   ")


def test_delete_grant_sentinel_is_distinct_from_none() -> None:
    assert DELETE_GRANT is not None
    assert isinstance(DELETE_GRANT, ConnectionStoreDelete)


def test_state_binding_requires_configured_instance_and_connector() -> None:
    with pytest.raises(DomainValidationError, match="configured_instance_id"):
        JiraDataCenterOAuthStateBinding(
            nonce="csrf-nonce",
            user_id="usr_1",
            workspace_id="ws_1",
            configured_instance_id="  ",
            connector_id="conn_1",
            expires_at=1.0,
        )
    with pytest.raises(DomainValidationError, match="connector_id"):
        JiraDataCenterOAuthStateBinding(
            nonce="csrf-nonce",
            user_id="usr_1",
            workspace_id="ws_1",
            configured_instance_id="url-abc",
            connector_id=" ",
            expires_at=1.0,
        )


def test_credential_reveal_protocol_is_structural() -> None:
    class _Stub:
        def reveal(self, workspace_id: str) -> JiraDataCenterCredentialSecrets | None:
            return None

    # Protocol without @runtime_checkable is structural for typing only.
    stub: JiraDataCenterCredentialReveal = _Stub()
    assert stub.reveal("ws_1") is None
