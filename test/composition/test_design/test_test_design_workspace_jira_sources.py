"""Test Design Jira registration from Hub workspace edition (#568)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from composition import container as composition_container
from composition.test_design.jira_cloud_source import JiraCloudTestDesignSource
from composition.test_design.jira_data_center_source import (
    JiraDataCenterTestDesignSource,
)
from infrastructure.config import JiraOAuthSettings, load_settings
from test.composition.jira.jira_fakes import seed_workspace_edition


def _xor_safe_settings(tmp_path: Path):
    """Deployment Cloud OAuth app seeded; no process Data Center env (XOR-safe)."""
    from infrastructure.config import DomainToolSettings
    from test.composition.jira.jira_fakes import jira_settings

    settings = jira_settings(load_settings(), tmp_path, seed_oauth=True)
    return replace(
        settings,
        document_catalog=replace(
            settings.document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id="ws_catalog",
        ),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
        jira_data_center=None,
        jira_oauth=JiraOAuthSettings(
            client_id="client-id",
            client_secret="client-secret",
            redirect_uri="http://127.0.0.1:8000/api/v1/connectors/jira/oauth/callback",
            frontend_redirect="http://localhost:3000/documents",
            token_path=tmp_path / "jira-oauth-connection.json",
            state_path=tmp_path / "jira-oauth-state.json",
            state_ttl_seconds=600,
        ),
    )


def test_registers_cloud_jira_from_workspace_edition_without_env_dc(
    tmp_path: Path,
) -> None:
    settings = _xor_safe_settings(tmp_path)
    seed_workspace_edition(settings, edition="cloud", workspace_id="ws_cloud")

    registry = composition_container.build_test_design_sources(
        settings, workspace_id="ws_cloud"
    )

    assert "github" in registry.providers
    assert "jira" in registry.providers
    assert isinstance(registry.resolve("jira"), JiraCloudTestDesignSource)


def test_registers_data_center_jira_from_workspace_edition_without_env_dc(
    tmp_path: Path,
) -> None:
    settings = _xor_safe_settings(tmp_path)
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id="ws_dc",
        base_url="https://jira.example.com",
        url_provenance="hub_admin",
    )

    registry = composition_container.build_test_design_sources(
        settings, workspace_id="ws_dc"
    )

    assert "github" in registry.providers
    assert "jira" in registry.providers
    assert isinstance(registry.resolve("jira"), JiraDataCenterTestDesignSource)


def test_omits_jira_when_workspace_edition_unset(tmp_path: Path) -> None:
    settings = _xor_safe_settings(tmp_path)
    seed_workspace_edition(settings, edition="cloud", workspace_id="ws_other")

    registry = composition_container.build_test_design_sources(
        settings, workspace_id="ws_unset"
    )

    assert registry.providers == ("github",)


def _facade_for(
    tmp_path: Path,
    settings,
    *,
    workspace_id: str,
    sources,
    jira_config_store=None,
):
    from composition.test_design.facade import TestDesignFacade
    from test.composition.test_design.test_design_fakes import FakeTestDesignChat

    facade = TestDesignFacade(
        settings=settings,
        store_path=tmp_path / "workspace.sqlite",
        workspace_id=workspace_id,
        sources=sources,
        jira_config_store=jira_config_store,
    )
    facade._build_chat_model = lambda: FakeTestDesignChat()  # type: ignore[method-assign]
    return facade


def test_explicit_jira_without_edition_raises_edition_not_selected(
    tmp_path: Path,
) -> None:
    from application.errors import JiraEditionNotSelectedError
    from composition.test_design.facade import (
        CreateTestDesignDraftRequest,
        SourceLocatorView,
    )

    settings = _xor_safe_settings(tmp_path)
    registry = composition_container.build_test_design_sources(
        settings, workspace_id="ws_unset"
    )
    facade = _facade_for(
        tmp_path, settings, workspace_id="ws_unset", sources=registry
    )

    with pytest.raises(JiraEditionNotSelectedError):
        facade.create_draft(
            CreateTestDesignDraftRequest(
                conversation_id="c1",
                source_locator=SourceLocatorView(provider="jira", locator="PROJ-1"),
            )
        )


def test_github_works_when_jira_edition_unset(tmp_path: Path) -> None:
    from composition.test_design.github_source import GitHubTestDesignSource

    settings = _xor_safe_settings(tmp_path)
    registry = composition_container.build_test_design_sources(
        settings, workspace_id="ws_unset"
    )

    assert isinstance(registry.resolve("github"), GitHubTestDesignSource)


def _vault_settings(tmp_path: Path):
    from infrastructure.config import CredentialVaultSettings
    from infrastructure.connectors.jira.data_center import configured_instance_id
    from infrastructure.providers.secret_crypto import SecretCrypto

    settings = _xor_safe_settings(tmp_path)
    crypto = SecretCrypto(master_key=b"\x42" * 32, key_version=1)
    return replace(
        settings,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32, key_version=1
        ),
    ), crypto


def _save_hub_pat(settings, *, workspace_id: str, base_url: str, pat: str, crypto):
    from domain.jira.data_center_credentials import JiraDataCenterCredential
    from infrastructure.connectors.jira.data_center import configured_instance_id
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterCredentialStore,
    )

    SqlJiraDataCenterCredentialStore(
        settings.document_catalog.sql_path, crypto=crypto
    ).save(
        workspace_id,
        JiraDataCenterCredential(
            credential_type="pat",
            configured_instance_id=configured_instance_id(base_url),
            connector_id="jira_dc_conn_1",
            access_token=None,
            refresh_token=None,
            pat=pat,
            access_token_expires_at=None,
            account_name="Ada",
            site=None,
            project_keys=("ENG",),
            last_synced_at=None,
            last_sync_new=None,
            last_sync_updated=None,
            last_sync_unchanged=None,
            last_sync_removed=None,
            last_sync_failed=None,
            reauthorization_required=False,
        ),
    )


def test_dc_reader_without_hub_credential_is_not_connected(tmp_path: Path) -> None:
    from application.errors import SourceNotConnectedError

    settings, _crypto = _vault_settings(tmp_path)
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id="ws_dc",
        base_url="https://jira.example.com",
        url_provenance="hub_admin",
    )
    source = composition_container.build_test_design_sources(
        settings, workspace_id="ws_dc"
    ).resolve("jira")

    with pytest.raises(SourceNotConnectedError):
        source.reader()


def test_hub_dc_keeps_acceptance_field_under_cloud_xor_safe_settings(
    tmp_path: Path,
) -> None:
    """Cloud OAuth app + Hub DC workspace must still honor JIRA_DC_ACCEPTANCE_* (#568)."""
    from domain.knowledge import SourceLocator

    settings, crypto = _vault_settings(tmp_path)
    settings = replace(
        settings, jira_dc_acceptance_criteria_field="customfield_10010"
    )
    assert settings.jira_data_center is None
    base_url = "https://jira.example.com"
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id="ws_dc",
        base_url=base_url,
        url_provenance="hub_admin",
    )
    _save_hub_pat(
        settings,
        workspace_id="ws_dc",
        base_url=base_url,
        pat="hub-vault-pat",
        crypto=crypto,
    )

    requested: list[tuple[str, ...]] = []

    class _Client:
        def get_issue(self, key: str, fields):
            requested.append(tuple(fields))
            return {
                "id": "1",
                "key": key,
                "fields": {
                    "summary": "Login",
                    "description": "Users log in.",
                    "updated": "2026-09-14T12:00:00.000+0000",
                    "customfield_10010": "Lockout after 5 attempts.",
                },
            }

    source = composition_container.build_test_design_sources(
        settings,
        workspace_id="ws_dc",
        jira_dc_client_factory=lambda _url, _token: _Client(),
    ).resolve("jira")

    assert isinstance(source, JiraDataCenterTestDesignSource)
    assert source._acceptance_criteria_field == "customfield_10010"
    document = source.reader().fetch(SourceLocator("jira", "ENG-7"))

    assert requested
    assert "customfield_10010" in requested[0]
    assert "Lockout after 5 attempts." in document.content


def test_dc_reader_uses_hub_vault_not_env_token(tmp_path: Path) -> None:
    from domain.knowledge import SourceLocator

    settings, crypto = _vault_settings(tmp_path)
    base_url = "https://jira.example.com"
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id="ws_dc",
        base_url=base_url,
        url_provenance="hub_admin",
    )
    _save_hub_pat(
        settings,
        workspace_id="ws_dc",
        base_url=base_url,
        pat="hub-vault-pat",
        crypto=crypto,
    )

    seen: list[tuple[str, str]] = []

    class _Client:
        def get_issue(self, key: str, fields):
            return {
                "id": "1",
                "key": key,
                "fields": {
                    "summary": "Login",
                    "description": "Users log in.",
                    "updated": "2026-09-14T12:00:00.000+0000",
                },
            }

    def factory(url: str, token: str):
        seen.append((url, token))
        return _Client()

    source = composition_container.build_test_design_sources(
        settings,
        workspace_id="ws_dc",
        jira_dc_client_factory=factory,
    ).resolve("jira")
    document = source.reader().fetch(SourceLocator("jira", "ENG-7"))

    assert seen == [(base_url, "hub-vault-pat")]
    assert "Login" in document.content


def test_data_center_without_base_url_raises_setup_required(tmp_path: Path) -> None:
    from application.errors import JiraSetupRequiredError
    from composition.test_design.facade import (
        CreateTestDesignDraftRequest,
        SourceLocatorView,
    )

    class _DcNoUrlStore:
        def get(self, workspace_id: str):
            return type(
                "Row",
                (),
                {"edition": "data_center", "base_url": None},
            )()

    settings = _xor_safe_settings(tmp_path)
    store = _DcNoUrlStore()
    registry = composition_container.build_test_design_sources(
        settings, workspace_id="ws_dc", jira_config_store=store
    )
    assert "jira" not in registry.providers
    facade = _facade_for(
        tmp_path,
        settings,
        workspace_id="ws_dc",
        sources=registry,
        jira_config_store=store,
    )

    with pytest.raises(JiraSetupRequiredError):
        facade.create_draft(
            CreateTestDesignDraftRequest(
                conversation_id="c1",
                source_locator=SourceLocatorView(provider="jira", locator="PROJ-1"),
            )
        )


def test_cloud_without_oauth_app_raises_setup_required_not_edition_error(
    tmp_path: Path,
) -> None:
    from application.errors import JiraEditionNotSelectedError, JiraSetupRequiredError
    from composition.test_design.facade import (
        CreateTestDesignDraftRequest,
        SourceLocatorView,
    )
    from infrastructure.config import DomainToolSettings

    settings = replace(
        load_settings(),
        document_catalog=replace(
            load_settings().document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id="ws_catalog",
        ),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
        jira_data_center=None,
        jira_oauth=JiraOAuthSettings(
            token_path=tmp_path / "jira-oauth-connection.json",
            state_path=tmp_path / "jira-oauth-state.json",
        ),
    )
    seed_workspace_edition(settings, edition="cloud", workspace_id="ws_cloud")
    registry = composition_container.build_test_design_sources(
        settings, workspace_id="ws_cloud"
    )
    assert "jira" not in registry.providers
    facade = _facade_for(
        tmp_path, settings, workspace_id="ws_cloud", sources=registry
    )

    with pytest.raises(JiraSetupRequiredError) as caught:
        facade.create_draft(
            CreateTestDesignDraftRequest(
                conversation_id="c1",
                source_locator=SourceLocatorView(provider="jira", locator="PROJ-1"),
            )
        )
    assert not isinstance(caught.value, JiraEditionNotSelectedError)
    assert "Cloud OAuth" in str(caught.value)
