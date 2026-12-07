"""HTTP coexistence: Cloud + DC Test Design in one process (#568).

Fakes only outbound Jira I/O. Workspace edition resolver, Hub vault lookup, and
adapter selection stay real.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from application.errors import JiraEditionNotSelectedError
from composition import container as composition_container
from composition.test_design.facade import (
    CreateTestDesignDraftRequest,
    GenerateTestDesignCasesRequest,
    PatchTestDesignDraftRequest,
    SourceLocatorView,
    TestDesignFacade,
)
from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller
from infrastructure.config import (
    CredentialVaultSettings,
    DomainToolSettings,
    JiraOAuthSettings,
    load_settings,
)
from infrastructure.connectors.jira.data_center import configured_instance_id
from infrastructure.connectors.jira.sql_data_center_credentials import (
    SqlJiraDataCenterCredentialStore,
)
from infrastructure.providers.secret_crypto import SecretCrypto
from presentation.http.app import create_app
from presentation.http.deps import get_settings, get_test_design_facade
from test.composition.jira.jira_fakes import (
    ACME,
    FakeGateway,
    connection,
    seed_deployment_oauth_app,
    seed_workspace_edition,
    stores,
)
from test.composition.test_design.test_design_fakes import FakeTestDesignChat
from domain.jira.data_center_credentials import JiraDataCenterCredential


class _IssueClient:
    def get_issue(self, key: str, fields: Sequence[str]) -> Mapping[str, object]:
        del fields
        return {
            "id": "10001",
            "key": key,
            "fields": {
                "summary": f"Summary {key}",
                "description": "Users log in with email.",
                "updated": "2026-09-14T12:00:00.000+0000",
            },
        }


def _xor_safe(tmp_path: Path):
    settings = load_settings()
    return replace(
        settings,
        document_catalog=replace(
            settings.document_catalog,
            sql_path=tmp_path / "catalog.sqlite",
            workspace_id="ws_catalog",
        ),
        domain_tools=DomainToolSettings(enabled_packs=("software-delivery",)),
        jira_data_center=None,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x42" * 32, key_version=1
        ),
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


def _facade(settings, *, workspace_id: str, sources) -> TestDesignFacade:
    facade = TestDesignFacade(
        settings=settings,
        store_path=settings.document_catalog.sql_path.parent / f"{workspace_id}.sqlite"
        if settings.document_catalog.sql_path is not None
        else Path("workspace.sqlite"),
        workspace_id=workspace_id,
        sources=sources,
    )
    facade._build_chat_model = lambda: FakeTestDesignChat()  # type: ignore[method-assign]
    return facade


def test_cloud_and_data_center_coexist_via_http_entry_points(tmp_path: Path) -> None:
    settings = _xor_safe(tmp_path)
    seed_deployment_oauth_app(
        settings,
        edition="cloud",
        client_id="client-id",
        client_secret="client-secret",
        redirect_uri="http://127.0.0.1:8000/api/v1/connectors/jira/oauth/callback",
        frontend_redirect="http://localhost:3000/documents",
    )
    seed_workspace_edition(settings, edition="cloud", workspace_id="ws_cloud")
    seed_workspace_edition(
        settings,
        edition="data_center",
        workspace_id="ws_dc",
        base_url="https://jira.example.com",
        url_provenance="hub_admin",
    )
    _, cloud_store = stores(settings, workspace_id="ws_cloud")
    cloud_store.save(connection(project_keys=("FD",), site=ACME))
    SqlJiraDataCenterCredentialStore(
        settings.document_catalog.sql_path,
        crypto=SecretCrypto(master_key=b"\x42" * 32, key_version=1),
    ).save(
        "ws_dc",
        JiraDataCenterCredential(
            credential_type="pat",
            configured_instance_id=configured_instance_id("https://jira.example.com"),
            connector_id="jira_dc_conn_1",
            access_token=None,
            refresh_token=None,
            pat="hub-pat",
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

    cloud_sources = composition_container.build_test_design_sources(
        settings,
        workspace_id="ws_cloud",
        jira_cloud_connection_store=cloud_store,
        jira_cloud_gateway=FakeGateway(),
        jira_cloud_client_factory=lambda _token, _cloud_id: _IssueClient(),
    )
    dc_sources = composition_container.build_test_design_sources(
        settings,
        workspace_id="ws_dc",
        jira_dc_client_factory=lambda _url, _token: _IssueClient(),
    )
    assert type(cloud_sources.resolve("jira")).__name__ == "JiraCloudTestDesignSource"
    assert type(dc_sources.resolve("jira")).__name__ == "JiraDataCenterTestDesignSource"

    def _http(workspace_id: str, sources) -> TestClient:
        app = create_app(cors_origins=())
        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_test_design_facade] = lambda: _facade(
            settings, workspace_id=workspace_id, sources=sources
        )
        return TestClient(app)

    cloud_http = _http("ws_cloud", cloud_sources)
    cloud_created = cloud_http.post(
        "/api/v1/test-design/drafts",
        json={
            "conversation_id": "c-cloud",
            "source_locator": {"provider": "jira", "locator": "FD-2"},
        },
    )
    assert cloud_created.status_code == 200, cloud_created.text

    dc_http = _http("ws_dc", dc_sources)
    dc_created = dc_http.post(
        "/api/v1/test-design/drafts",
        json={
            "conversation_id": "c-dc",
            "source_locator": {"provider": "jira", "locator": "ENG-7"},
        },
    )
    assert dc_created.status_code == 200, dc_created.text


def test_one_workspace_github_and_jira_share_suggest_and_generate(
    tmp_path: Path,
) -> None:
    settings = _xor_safe(tmp_path)
    seed_deployment_oauth_app(
        settings,
        edition="cloud",
        client_id="client-id",
        client_secret="client-secret",
        redirect_uri="http://127.0.0.1:8000/api/v1/connectors/jira/oauth/callback",
        frontend_redirect="http://localhost:3000/documents",
    )
    seed_workspace_edition(settings, edition="cloud", workspace_id="ws_mixed")
    _, cloud_store = stores(settings, workspace_id="ws_mixed")
    cloud_store.save(connection(project_keys=("FD",), site=ACME))
    class _GitHubClient:
        def get_issue(self, owner: str, repo: str, number: int) -> Mapping[str, object]:
            return {
                "node_id": "ISSUE_x",
                "number": number,
                "title": f"{owner}/{repo}#{number}",
                "body": "Acceptance criteria: users can log in.",
                "html_url": f"https://github.com/{owner}/{repo}/issues/{number}",
                "updated_at": "2026-09-14T12:00:00Z",
            }

    sources = composition_container.build_test_design_sources(
        settings,
        workspace_id="ws_mixed",
        client_factory=lambda _token: _GitHubClient(),
        jira_cloud_connection_store=cloud_store,
        jira_cloud_gateway=FakeGateway(),
        jira_cloud_client_factory=lambda _token, _cloud_id: _IssueClient(),
    )
    facade = _facade(settings, workspace_id="ws_mixed", sources=sources)

    jira_draft = facade.create_draft(
        CreateTestDesignDraftRequest(
            conversation_id="c1",
            source_locator=SourceLocatorView(provider="jira", locator="FD-2"),
        )
    )
    assert jira_draft.candidates
    selected = tuple(
        replace(c, selected=True) if i == 0 else replace(c, selected=False)
        for i, c in enumerate(jira_draft.candidates)
    )
    patched = facade.patch_draft(
        jira_draft.draft_id,
        PatchTestDesignDraftRequest(
            expected_version=jira_draft.version, candidates=selected
        ),
    )
    confirmed = facade.confirm_draft(
        patched.draft_id, expected_version=patched.version
    )
    generated = facade.generate_cases(
        confirmed.draft_id,
        GenerateTestDesignCasesRequest(expected_version=confirmed.version),
    )
    assert generated.generated_cases

    gh_draft = facade.create_draft(
        CreateTestDesignDraftRequest(
            conversation_id="c2",
            source_locator=SourceLocatorView(
                provider="github", locator="acme/app#1"
            ),
        )
    )
    assert gh_draft.candidates


def test_unconfigured_workspace_github_ok_jira_typed_setup_error(
    tmp_path: Path,
) -> None:
    settings = _xor_safe(tmp_path)

    class _GitHubClient:
        def get_issue(self, owner: str, repo: str, number: int) -> Mapping[str, object]:
            return {
                "node_id": "ISSUE_x",
                "number": number,
                "title": f"{owner}/{repo}#{number}",
                "body": "Acceptance criteria: users can log in.",
                "html_url": f"https://github.com/{owner}/{repo}/issues/{number}",
                "updated_at": "2026-09-14T12:00:00Z",
            }

    sources = composition_container.build_test_design_sources(
        settings,
        workspace_id="ws_unset",
        client_factory=lambda _token: _GitHubClient(),
    )
    facade = _facade(settings, workspace_id="ws_unset", sources=sources)

    gh = facade.create_draft(
        CreateTestDesignDraftRequest(
            conversation_id="c1",
            source_locator=SourceLocatorView(
                provider="github", locator="acme/app#1"
            ),
        )
    )
    assert gh.candidates

    with pytest.raises(JiraEditionNotSelectedError):
        facade.create_draft(
            CreateTestDesignDraftRequest(
                conversation_id="c2",
                source_locator=SourceLocatorView(provider="jira", locator="FD-2"),
            )
        )
