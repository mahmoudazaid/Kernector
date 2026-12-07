"""Hub-mode Jira Data Center credential composition (#452); offline fakes only."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from datetime import UTC, datetime

from application.errors import (
    JiraDataCenterCredentialsRejectedError,
    JiraDataCenterHubCredentialModeError,
    JiraDataCenterInstanceRebindRequiredError,
    JiraNotConnectedError,
    JiraReauthorizationRequiredError,
    JiraSelectionRequiredError,
)
from composition.jira import data_center as jira_dc
from composition.jira.data_center_hub import (
    JiraDataCenterOAuthGrant,
    bound_hub_credential_store,
    complete_hub_oauth,
    hub_disconnect,
    hub_oauth_state_store,
    hub_put_selection,
    hub_reconnect,
    hub_status,
    hub_sync,
    rebind_purge_hub,
    refuse_env_token_fallback,
    start_hub_oauth,
    submit_hub_pat,
    validate_hub_credential,
)
from domain.knowledge import CatalogDocument, CatalogStatus, SourceReference, SourceType
from infrastructure.config import CredentialVaultSettings, load_settings
from infrastructure.connectors.jira.data_center import configured_instance_id
from infrastructure.connectors.jira.data_center_state import JiraDataCenterStateStore
from infrastructure.providers.secret_crypto import SecretCrypto
from test.composition.jira.jira_fakes import (
    DC_BASE_URL,
    DC_OTHER_SITE,
    DC_TOKEN,
    FakeDataCenterClient,
    dc_settings,
    dc_store,
    seed_workspace_edition,
)
from test.document_doubles import InMemoryDocumentCatalog
from test.doubles import InMemoryVectorStore

_NOW = datetime(2026, 9, 1, tzinfo=UTC)

_WS_A = "ws_a"
_WS_B = "ws_b"
_USER = "usr_1"


def _crypto(key: bytes | None = None) -> SecretCrypto:
    return SecretCrypto(master_key=key or (b"\x42" * 32), key_version=1)


def _seed_dc(settings, *, workspace_id: str, base_url: str = DC_BASE_URL) -> None:
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id=workspace_id,
        base_url=base_url,
        url_provenance="hub_admin",
    )


def _hub_settings(tmp_path: Path, **kwargs):
    base = dc_settings(load_settings(), tmp_path, **kwargs)
    catalog = replace(
        base.document_catalog,
        sql_path=tmp_path / "catalog.sqlite",
        workspace_id=_WS_A,
    )
    return replace(
        base,
        document_catalog=catalog,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32,
            key_version=1,
        ),
        # Hub mode does not require env token; keep base_url only when requested.
    )


@pytest.fixture
def settings(tmp_path: Path):
    return _hub_settings(tmp_path, token=None)


@pytest.fixture(autouse=True)
def _no_real_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    def _refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("tests must inject a fake Data Center client")

    monkeypatch.setattr(
        "infrastructure.connectors.jira.data_center.HttpJiraDataCenterClient", _refuse
    )


def test_hub_mode_never_writes_json_state_file(settings, tmp_path: Path) -> None:
    client = FakeDataCenterClient()
    view = submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="hub-pat-secret",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    assert view.credential_type == "pat"
    assert settings.jira_data_center is not None
    assert not settings.jira_data_center.state_path.exists()
    env_store = JiraDataCenterStateStore(settings.jira_data_center.state_path)
    assert env_store.load() is None


def test_env_mode_never_touches_hub_sql(settings, tmp_path: Path) -> None:
    """Env composition keeps using JSON state; Hub SQL stays empty."""
    settings_env = replace(
        settings,
        jira_data_center=replace(
            settings.jira_data_center,  # type: ignore[arg-type]
            token=DC_TOKEN,
        ),
    )
    store = dc_store(settings_env)
    client = FakeDataCenterClient()
    jira_dc.put_selection(
        settings_env,
        project_keys=["ENG"],
        state_store=store,
        client_factory=client.factory,
    )
    bound = bound_hub_credential_store(
        settings_env, workspace_id=_WS_A, crypto=_crypto()
    )
    assert bound.load() is None
    assert store.load() is not None


def test_refuse_env_token_fallback_is_explicit() -> None:
    with pytest.raises(JiraDataCenterHubCredentialModeError, match="fall back"):
        refuse_env_token_fallback()


def test_configured_instance_mismatch_requires_rebind(settings, tmp_path: Path) -> None:
    client = FakeDataCenterClient()
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="hub-pat-secret",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    # Rebind is keyed to the persisted workspace base_url, not process env.
    _seed_dc(settings, workspace_id=_WS_A, base_url="https://other.example.com/jira")
    bound = bound_hub_credential_store(settings, workspace_id=_WS_A, crypto=_crypto())
    with pytest.raises(JiraDataCenterInstanceRebindRequiredError):
        bound.load()
    rebind_purge_hub(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        catalog=InMemoryDocumentCatalog(),
        vector_store=InMemoryVectorStore(),
    )
    assert (
        bound_hub_credential_store(settings, workspace_id=_WS_A, crypto=_crypto()).load()
        is None
    )


def test_workspace_isolation_on_disconnect(settings, tmp_path: Path) -> None:
    client = FakeDataCenterClient()
    _seed_dc(settings, workspace_id=_WS_B)
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-a",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    submit_hub_pat(
        settings,
        workspace_id=_WS_B,
        pat="pat-b",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    hub_disconnect(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        catalog=InMemoryDocumentCatalog(),
        vector_store=InMemoryVectorStore(),
    )
    assert (
        bound_hub_credential_store(settings, workspace_id=_WS_A, crypto=_crypto()).load()
        is None
    )
    other = bound_hub_credential_store(
        settings, workspace_id=_WS_B, crypto=_crypto()
    ).load()
    assert other is not None
    assert other.has_secret is True


def test_pat_submission_is_write_only_at_api_boundary(settings, tmp_path: Path) -> None:
    client = FakeDataCenterClient()
    view = submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-once-only-secret",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    assert "pat-once-only-secret" not in repr(view)
    assert not hasattr(view, "pat")
    secrets = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    ).reveal()
    assert secrets is not None
    assert secrets.pat == "pat-once-only-secret"


def test_oauth_state_rejects_cross_instance(settings, tmp_path: Path) -> None:
    start = start_hub_oauth(
        settings,
        user_id=_USER,
        workspace_id=_WS_A,
        crypto=_crypto(),
    )
    states = hub_oauth_state_store(settings, crypto=_crypto())
    assert (
        states.consume(
            start.state,
            user_id=_USER,
            workspace_id=_WS_A,
            configured_instance_id="url-otherotherother",
        )
        is None
    )


def test_complete_hub_oauth_persists_encrypted_grant(settings, tmp_path: Path) -> None:
    client = FakeDataCenterClient()
    start = start_hub_oauth(
        settings,
        user_id=_USER,
        workspace_id=_WS_A,
        crypto=_crypto(),
    )
    view = complete_hub_oauth(
        settings,
        state=start.state,
        code="auth-code",
        user_id=_USER,
        workspace_id=_WS_A,
        connector_id=start.connector_id,
        grant=JiraDataCenterOAuthGrant(
            access_token="oauth-access",
            refresh_token="oauth-refresh",
            expires_in=3600,
            account_name="Ada",
        ),
        crypto=_crypto(),
        client_factory=client.factory,
    )
    assert view.credential_type == "oauth"
    assert view.account_name == "Ada"
    assert not hasattr(view, "access_token")
    secrets = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    ).reveal()
    assert secrets is not None
    assert secrets.access_token == "oauth-access"
    assert secrets.refresh_token == "oauth-refresh"


def test_rejected_credential_affects_only_owner(settings, tmp_path: Path) -> None:
    good = FakeDataCenterClient()
    bad = FakeDataCenterClient(reject=True)
    _seed_dc(settings, workspace_id=_WS_B)
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-a",
        crypto=_crypto(),
        client_factory=good.factory,
    )
    submit_hub_pat(
        settings,
        workspace_id=_WS_B,
        pat="pat-b",
        crypto=_crypto(),
        client_factory=good.factory,
    )
    with pytest.raises(JiraDataCenterCredentialsRejectedError):
        validate_hub_credential(
            settings,
            workspace_id=_WS_A,
            crypto=_crypto(),
            client_factory=bad.factory,
        )
    status_a = hub_status(settings, workspace_id=_WS_A, crypto=_crypto())
    status_b = hub_status(settings, workspace_id=_WS_B, crypto=_crypto())
    assert status_a.reauthorization_required is True
    assert status_b.reauthorization_required is False
    assert status_b.connected is True


def test_hub_status_missing_grant_is_setup_not_env_fallback(
    settings, tmp_path: Path
) -> None:
    # Even if env token were present, Hub status must not claim connected.
    settings_with_env = replace(
        settings,
        jira_data_center=replace(
            settings.jira_data_center,  # type: ignore[arg-type]
            token=DC_TOKEN,
        ),
    )
    status = hub_status(settings_with_env, workspace_id=_WS_A, crypto=_crypto())
    assert status.connected is False
    assert status.connection_state == "setup_required"
    # oauth_ready comes from deployment OAuth app store, not env token.
    assert status.oauth_ready is True
    assert status.pat_connect_available is True


def test_reconnect_preserves_selection(settings, tmp_path: Path) -> None:
    client = FakeDataCenterClient()
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-a",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    hub_put_selection(
        settings,
        workspace_id=_WS_A,
        project_keys=["ENG", "OPS"],
        crypto=_crypto(),
        client_factory=client.factory,
    )
    view = hub_reconnect(settings, workspace_id=_WS_A, crypto=_crypto())
    assert view is not None
    assert view.reauthorization_required is True
    assert view.project_keys == ("ENG", "OPS")
    assert view.has_secret is False


def test_disconnect_is_retry_safe(settings, tmp_path: Path) -> None:
    client = FakeDataCenterClient()
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-a",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    hub_disconnect(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        catalog=InMemoryDocumentCatalog(),
        vector_store=InMemoryVectorStore(),
    )
    hub_disconnect(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        catalog=InMemoryDocumentCatalog(),
        vector_store=InMemoryVectorStore(),
    )
    assert (
        bound_hub_credential_store(settings, workspace_id=_WS_A, crypto=_crypto()).load()
        is None
    )


def test_validate_without_hub_grant_does_not_use_env_token(
    settings, tmp_path: Path
) -> None:
    settings_with_env = replace(
        settings,
        jira_data_center=replace(
            settings.jira_data_center,  # type: ignore[arg-type]
            token=DC_TOKEN,
        ),
    )
    with pytest.raises(JiraNotConnectedError):
        validate_hub_credential(
            settings_with_env,
            workspace_id=_WS_A,
            crypto=_crypto(),
            client_factory=FakeDataCenterClient().factory,
        )


def test_configured_instance_id_from_admin_url_only() -> None:
    assert configured_instance_id(DC_BASE_URL).startswith("url-")
    assert configured_instance_id(DC_BASE_URL) == configured_instance_id(
        DC_BASE_URL.rstrip("/") + "/"
    )


def test_submit_hub_pat_after_reconnect_succeeds(settings, tmp_path: Path) -> None:
    client = FakeDataCenterClient()
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-first",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    hub_put_selection(
        settings,
        workspace_id=_WS_A,
        project_keys=["ENG"],
        crypto=_crypto(),
        client_factory=client.factory,
    )
    hub_reconnect(settings, workspace_id=_WS_A, crypto=_crypto())
    view = submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-second",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    assert view.has_secret is True
    assert view.reauthorization_required is False
    assert view.project_keys == ("ENG",)
    secrets = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    ).reveal()
    assert secrets is not None
    assert secrets.pat == "pat-second"


def test_mistyped_pat_does_not_wipe_stored_credential(settings, tmp_path: Path) -> None:
    good = FakeDataCenterClient()
    bad = FakeDataCenterClient(reject=True)
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-good",
        crypto=_crypto(),
        client_factory=good.factory,
    )
    with pytest.raises(JiraDataCenterCredentialsRejectedError):
        submit_hub_pat(
            settings,
            workspace_id=_WS_A,
            pat="pat-typo",
            crypto=_crypto(),
            client_factory=bad.factory,
        )
    view = bound_hub_credential_store(
        settings, workspace_id=_WS_A, crypto=_crypto()
    ).load()
    assert view is not None
    assert view.has_secret is True
    assert view.reauthorization_required is False
    validate_hub_credential(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        client_factory=good.factory,
    )


def test_oauth_complete_on_new_server_id_clears_selection_and_docs(
    settings, tmp_path: Path
) -> None:
    client = FakeDataCenterClient()
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-a",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    selection = hub_put_selection(
        settings,
        workspace_id=_WS_A,
        project_keys=["ENG"],
        crypto=_crypto(),
        client_factory=client.factory,
    )
    connector_id = selection.connector_id
    assert connector_id is not None
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(
        CatalogDocument(
            reference=SourceReference("SRV-1/ENG:ENG-1", SourceType.JIRA),
            file_name="x.md",
            title="x",
            content_format="markdown",
            status=CatalogStatus.READY,
            created_at=_NOW,
            updated_at=_NOW,
            chunk_count=1,
            error=None,
            revision="r",
            connector_id=connector_id,
        )
    )
    hub_reconnect(settings, workspace_id=_WS_A, crypto=_crypto())
    start = start_hub_oauth(
        settings,
        user_id=_USER,
        workspace_id=_WS_A,
        crypto=_crypto(),
    )
    migrated = FakeDataCenterClient(site=DC_OTHER_SITE)
    view = complete_hub_oauth(
        settings,
        state=start.state,
        code="auth-code",
        user_id=_USER,
        workspace_id=_WS_A,
        connector_id=start.connector_id,
        grant=JiraDataCenterOAuthGrant(
            access_token="oauth-access",
            refresh_token="oauth-refresh",
            expires_in=3600,
            account_name="Ada",
        ),
        crypto=_crypto(),
        client_factory=migrated.factory,
        catalog=catalog,
        vector_store=InMemoryVectorStore(),
    )
    assert view.site is not None
    assert view.site.instance_id == "SRV-2"
    assert view.project_keys == ()
    assert list(catalog.all()) == []
    with pytest.raises(JiraSelectionRequiredError):
        hub_sync(
            settings,
            workspace_id=_WS_A,
            crypto=_crypto(),
            client_factory=migrated.factory,
            catalog=catalog,
            vector_store=InMemoryVectorStore(),
        )


def test_wrong_vault_key_allows_reconnect_and_replace(
    settings, tmp_path: Path
) -> None:
    """Undecryptable ciphertext must not trap the workspace on disconnect-only."""
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterCredentialStore,
    )

    key_a = _crypto(b"\x42" * 32)
    key_b = _crypto(b"\x99" * 32)
    client = FakeDataCenterClient()
    path = settings.document_catalog.sql_path
    assert path is not None
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-with-key-a",
        crypto=key_a,
        client_factory=client.factory,
    )
    hub_put_selection(
        settings,
        workspace_id=_WS_A,
        project_keys=["ENG"],
        crypto=key_a,
        client_factory=client.factory,
    )

    status = hub_status(settings, workspace_id=_WS_A, crypto=key_b)
    assert status.reauthorization_required is True
    assert status.connected is False
    assert status.project_keys == ("ENG",)

    # Status must stay read-only: correcting the vault key restores the grant.
    restored = validate_hub_credential(
        settings,
        workspace_id=_WS_A,
        crypto=key_a,
        client_factory=client.factory,
    )
    assert restored.has_secret is True
    assert restored.reauthorization_required is False

    with pytest.raises(JiraReauthorizationRequiredError):
        validate_hub_credential(
            settings,
            workspace_id=_WS_A,
            crypto=key_b,
            client_factory=client.factory,
        )

    reconnected = hub_reconnect(settings, workspace_id=_WS_A, crypto=key_b)
    assert reconnected is not None
    assert reconnected.reauthorization_required is True
    assert reconnected.has_secret is False
    assert reconnected.project_keys == ("ENG",)

    replaced = submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-with-key-b",
        crypto=key_b,
        client_factory=client.factory,
    )
    assert replaced.has_secret is True
    assert replaced.reauthorization_required is False
    assert replaced.project_keys == ("ENG",)
    assert (
        SqlJiraDataCenterCredentialStore(path, crypto=key_b).reveal(_WS_A).pat
        == "pat-with-key-b"
    )


def test_hub_reconnect_raises_rebind_when_base_url_changes(
    settings, tmp_path: Path
) -> None:
    client = FakeDataCenterClient()
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-a",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    _seed_dc(settings, workspace_id=_WS_A, base_url="https://other.example.com/jira")
    with pytest.raises(JiraDataCenterInstanceRebindRequiredError):
        hub_reconnect(settings, workspace_id=_WS_A, crypto=_crypto())
    # Original instance credential remains usable after reverting the URL.
    _seed_dc(settings, workspace_id=_WS_A, base_url=DC_BASE_URL)
    view = validate_hub_credential(
        settings,
        workspace_id=_WS_A,
        crypto=_crypto(),
        client_factory=client.factory,
    )
    assert view.has_secret is True


def test_clear_secrets_does_not_decrypt(tmp_path: Path) -> None:
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterCredentialStore,
    )
    from domain.jira.data_center_credentials import JiraDataCenterCredential, JiraDataCenterSite

    path = tmp_path / "catalog.sqlite"
    store_a = SqlJiraDataCenterCredentialStore(path, crypto=_crypto(b"\x42" * 32))
    store_a.save(
        _WS_A,
        JiraDataCenterCredential(
            credential_type="pat",
            configured_instance_id="url-aaaaaaaaaaaaaaaa",
            connector_id="conn_1",
            pat="pat-secret-value",
            site=JiraDataCenterSite(
                instance_id="SRV-1",
                site_url=DC_BASE_URL,
                name="Example",
            ),
            project_keys=("ENG",),
        ),
    )
    store_b = SqlJiraDataCenterCredentialStore(path, crypto=_crypto(b"\x99" * 32))
    view = store_b.clear_secrets(_WS_A)
    assert view is not None
    assert view.has_secret is False
    assert view.reauthorization_required is True
    assert view.project_keys == ("ENG",)
    assert view.connector_id == "conn_1"


def test_pat_rotation_on_new_server_id_clears_selection(
    settings, tmp_path: Path
) -> None:
    client = FakeDataCenterClient()
    submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-a",
        crypto=_crypto(),
        client_factory=client.factory,
    )
    hub_put_selection(
        settings,
        workspace_id=_WS_A,
        project_keys=["ENG"],
        crypto=_crypto(),
        client_factory=client.factory,
    )
    migrated = FakeDataCenterClient(site=DC_OTHER_SITE)
    view = submit_hub_pat(
        settings,
        workspace_id=_WS_A,
        pat="pat-rotated",
        crypto=_crypto(),
        client_factory=migrated.factory,
        catalog=InMemoryDocumentCatalog(),
        vector_store=InMemoryVectorStore(),
    )
    assert view.site is not None
    assert view.site.instance_id == "SRV-2"
    assert view.project_keys == ()
    assert view.has_secret is True
    with pytest.raises(JiraSelectionRequiredError):
        hub_sync(
            settings,
            workspace_id=_WS_A,
            crypto=_crypto(),
            client_factory=migrated.factory,
            catalog=InMemoryDocumentCatalog(),
            vector_store=InMemoryVectorStore(),
        )
