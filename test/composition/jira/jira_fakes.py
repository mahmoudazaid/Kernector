"""Offline fakes for Jira composition tests: no Atlassian calls, no live tokens."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from domain.errors import ConnectorAuthError, ConnectorNotFoundError
from infrastructure.config import (
    JiraDataCenterSettings,
    JiraOAuthSettings,
    JiraSettings,
    Settings,
    load_settings,
)
from infrastructure.connectors.jira.client import (
    JiraIssuePage,
    JiraProject,
    JiraProjectPage,
)
from infrastructure.connectors.jira.data_center_state import JiraDataCenterStateStore
from composition.jira.cloud import WorkspaceBoundJiraGrantStore
from infrastructure.connectors.jira.oauth import (
    AccessibleResource,
    JiraOAuthConnection,
    JiraOAuthGrant,
)
from infrastructure.connectors.jira.site import JiraSite
from infrastructure.connectors.jira.sql_oauth import (
    SqlJiraOAuthGrantStore,
    SqlJiraOAuthStateStore,
)

SECRET = "atl-secret-token-value"
READ = ("read:jira-work", "read:jira-user", "read:me")
DEFAULT_WORKSPACE_ID = "ws_a"

ACME = JiraSite(cloud_id="cloud-acme", site_url="https://acme.atlassian.net", name="Acme")
BETA = JiraSite(cloud_id="cloud-beta", site_url="https://beta.atlassian.net", name="Beta")


def resource(site: JiraSite, scopes: Sequence[str] = READ) -> AccessibleResource:
    return AccessibleResource(
        id=site.cloud_id, name=site.name, url=site.site_url, scopes=tuple(scopes)
    )


def seed_workspace_edition(
    settings: Settings,
    *,
    edition: str,
    workspace_id: str | None = None,
    base_url: str | None = None,
    url_provenance: str | None = None,
) -> None:
    """Persist Hub edition so seam-3 routing does not fail closed in unit tests."""
    from domain.jira.workspace_config import WorkspaceJiraConfig
    from infrastructure.connectors.jira.sql_workspace_config import (
        SqlWorkspaceJiraConfigStore,
    )

    path = settings.document_catalog.sql_path
    assert path is not None
    target = workspace_id or settings.document_catalog.workspace_id or DEFAULT_WORKSPACE_ID
    store = SqlWorkspaceJiraConfigStore(path)
    existing = store.get(target)
    version = existing.version if existing is not None else 0
    store.save(
        WorkspaceJiraConfig(
            workspace_id=target,
            edition=edition,  # type: ignore[arg-type]
            base_url=base_url if base_url is not None else (existing.base_url if existing else None),
            url_provenance=(
                url_provenance  # type: ignore[arg-type]
                if url_provenance is not None
                else (existing.url_provenance if existing else None)
            ),
            version=version,
        ),
        expected_version=version,
    )


def seed_deployment_oauth_app(
    settings: Settings,
    *,
    edition: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    frontend_redirect: str,
) -> None:
    """Persist a complete deployment OAuth app for DB-only product resolve (#570)."""
    from application.jira.oauth_app_settings import (
        UpsertJiraOAuthAppRequest,
        UpsertJiraOAuthAppSettings,
    )
    from infrastructure.connectors.jira.sql_oauth_apps import SqlJiraOAuthAppStore
    from infrastructure.providers.secret_crypto import SecretCrypto
    from infrastructure.providers.sql_deployment_reveal import (
        SqlDeploymentCredentialSecretReveal,
    )
    from infrastructure.providers.sql_deployment_store import (
        SqlDeploymentCredentialStore,
    )

    path = settings.document_catalog.sql_path
    assert path is not None
    vault = settings.credential_vault
    assert vault.master_key is not None and vault.key_version is not None
    crypto = SecretCrypto(master_key=vault.master_key, key_version=vault.key_version)
    credentials = SqlDeploymentCredentialStore(path, crypto=crypto)
    reveal = SqlDeploymentCredentialSecretReveal(path, crypto=crypto)
    UpsertJiraOAuthAppSettings(
        app_store=SqlJiraOAuthAppStore(path),
        credential_store=credentials,
        reveal=reveal,
    )(
        UpsertJiraOAuthAppRequest(
            edition=edition,  # type: ignore[arg-type]
            client_id=client_id,
            redirect_uri=redirect_uri,
            frontend_redirect=frontend_redirect,
            client_secret=client_secret,
            actor_user_id="usr_test",
        )
    )


def jira_settings(
    base: Settings,
    tmp_path: Path,
    *,
    seed_oauth: bool = True,
    **jira: object,
) -> Settings:
    from infrastructure.config import CredentialVaultSettings

    catalog = replace(
        base.document_catalog,
        sql_path=tmp_path / "catalog.sqlite",
        workspace_id=DEFAULT_WORKSPACE_ID,
    )
    oauth = JiraOAuthSettings(
        client_id="client-id",
        client_secret="client-secret",
        redirect_uri="http://127.0.0.1:8000/api/v1/connectors/jira/oauth/callback",
        frontend_redirect="http://localhost:3000/documents",
        token_path=tmp_path / "jira-oauth-connection.json",
        state_path=tmp_path / "jira-oauth-state.json",
        state_ttl_seconds=600,
    )
    settings = replace(
        base,
        document_catalog=catalog,
        workspace_ai_env_fallback=True,
        workspace_ai_env_fallback_workspace_id=DEFAULT_WORKSPACE_ID,
        credential_vault=CredentialVaultSettings(
            master_key=b"\x41" * 32, key_version=1
        ),
        jira=JiraSettings(**jira),  # type: ignore[arg-type]
        jira_oauth=oauth,
    )
    seed_workspace_edition(settings, edition="cloud")
    if seed_oauth:
        seed_deployment_oauth_app(
            settings,
            edition="cloud",
            client_id="client-id",
            client_secret="client-secret",
            redirect_uri="http://127.0.0.1:8000/api/v1/connectors/jira/oauth/callback",
            frontend_redirect="http://localhost:3000/documents",
        )
    return settings


def stores(
    settings: Settings, *, workspace_id: str = DEFAULT_WORKSPACE_ID
) -> tuple[SqlJiraOAuthStateStore, WorkspaceBoundJiraGrantStore]:
    path = settings.document_catalog.sql_path
    assert path is not None
    oauth = settings.jira_oauth
    return (
        SqlJiraOAuthStateStore(path, ttl_seconds=oauth.state_ttl_seconds),
        WorkspaceBoundJiraGrantStore(SqlJiraOAuthGrantStore(path), workspace_id),
    )


def connection(**overrides: object) -> JiraOAuthConnection:
    values: dict[str, object] = {
        "access_token": f"{SECRET}-access-0",
        "refresh_token": f"{SECRET}-refresh-0",
        "access_token_expires_at": 4_000_000_000.0,
        "account_name": "Ada",
        "site": ACME,
        "project_keys": ("ENG",),
        "connector_id": "conn-1",
    }
    values.update(overrides)
    return JiraOAuthConnection(**values)  # type: ignore[arg-type]


@dataclass
class FakeGateway:
    """Rotating refresh by default; queue exceptions or grants in ``refresh_results``."""

    resources: list[AccessibleResource] = field(default_factory=lambda: [resource(ACME)])
    refresh_results: list[JiraOAuthGrant | Exception] = field(default_factory=list)
    rejected_tokens: set[str] = field(default_factory=set)
    exchange_error: Exception | None = None
    refresh_calls: list[str] = field(default_factory=list)
    on_refresh: Callable[[], None] | None = None
    on_fetch: Callable[[str], None] | None = None
    fetch_tokens: list[str] = field(default_factory=list)

    def exchange_code(self, code: str) -> JiraOAuthGrant:
        if self.exchange_error is not None:
            raise self.exchange_error
        assert code == "code"
        return JiraOAuthGrant(
            access_token=f"{SECRET}-access-0",
            refresh_token=f"{SECRET}-refresh-0",
            expires_in=3600,
        )

    def refresh(self, refresh_token: str) -> JiraOAuthGrant:
        self.refresh_calls.append(refresh_token)
        if self.on_refresh is not None:
            self.on_refresh()
        if self.refresh_results:
            result = self.refresh_results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        n = len(self.refresh_calls)
        return JiraOAuthGrant(
            access_token=f"{SECRET}-access-{n}",
            refresh_token=f"{SECRET}-refresh-{n}",
            expires_in=3600,
        )

    def fetch_accessible_resources(self, access_token: str) -> tuple[AccessibleResource, ...]:
        self.fetch_tokens.append(access_token)
        if self.on_fetch is not None:
            self.on_fetch(access_token)
        if access_token in self.rejected_tokens:
            raise ConnectorAuthError("rejected")
        return tuple(self.resources)

    def fetch_account_name(self, access_token: str) -> str | None:
        return "Ada"


def issue(key: str, updated: str = "2026-09-01T10:00:00.000+0000") -> dict[str, object]:
    return {
        "id": key.replace("-", ""),
        "key": key,
        "fields": {"summary": f"Summary of {key}", "updated": updated},
    }


@dataclass
class FakeJiraClient:
    """One fake site. Projects map key -> issues; tokens in ``rejected`` fail auth."""

    projects: Mapping[str, Sequence[Mapping[str, object]]] = field(
        default_factory=lambda: {"ENG": [issue("ENG-1")], "OPS": [issue("OPS-1")]}
    )
    rejected: set[str] = field(default_factory=set)
    calls: list[tuple[str, str]] = field(default_factory=list)
    error: Exception | None = None

    def factory(self, access_token: str, cloud_id: str) -> _BoundClient:
        self.calls.append((access_token, cloud_id))
        return _BoundClient(self, access_token)


@dataclass
class _BoundClient:
    owner: FakeJiraClient
    token: str

    def _check(self) -> None:
        if self.token in self.owner.rejected:
            raise ConnectorAuthError("rejected")
        if self.owner.error is not None:
            raise self.owner.error

    def search_issues(
        self,
        jql: str,
        fields: Sequence[str],
        page_size: int,
        next_page_token: str | None,
    ) -> JiraIssuePage:
        self._check()
        key = jql.split('"')[1]
        return JiraIssuePage(
            issues=tuple(self.owner.projects.get(key, ())), next_page_token=None, is_last=True
        )

    def list_projects(self, *, start_at: int, max_results: int) -> JiraProjectPage:
        self._check()
        keys = sorted(self.owner.projects)
        chunk = keys[start_at : start_at + max_results]
        is_last = start_at + len(chunk) >= len(keys)
        return JiraProjectPage(
            items=tuple(JiraProject(key=k, name=f"{k} project") for k in chunk),
            is_last=is_last,
            next_start_at=None if is_last else start_at + len(chunk),
        )

    def get_project(self, key: str) -> JiraProject:
        self._check()
        if key not in self.owner.projects:
            raise ConnectorNotFoundError("missing")
        return JiraProject(key=key, name=f"{key} project")


DC_TOKEN = "dc-personal-access-token-secret"
DC_BASE_URL = "https://jira.example.com/jira"
DC_SITE = JiraSite(cloud_id="SRV-1", site_url=DC_BASE_URL, name="Example Jira")
DC_OTHER_SITE = JiraSite(cloud_id="SRV-2", site_url=DC_BASE_URL, name="Migrated Jira")


def dc_settings(
    base: Settings,
    tmp_path: Path,
    *,
    base_url: str | None = DC_BASE_URL,
    token: str | None = DC_TOKEN,
    seed_oauth: bool = True,
    **jira: object,
) -> Settings:
    from infrastructure.config import CredentialVaultSettings
    from infrastructure.connectors.jira.data_center import configured_instance_id
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterCredentialStore,
    )
    from infrastructure.providers.secret_crypto import SecretCrypto
    from domain.jira.data_center_credentials import JiraDataCenterCredential

    catalog = replace(
        base.document_catalog,
        sql_path=tmp_path / "catalog.sqlite",
        workspace_id=DEFAULT_WORKSPACE_ID,
    )
    master_key = b"\x42" * 32
    settings = replace(
        base,
        document_catalog=catalog,
        workspace_ai_env_fallback=True,
        workspace_ai_env_fallback_workspace_id=DEFAULT_WORKSPACE_ID,
        credential_vault=CredentialVaultSettings(
            master_key=master_key, key_version=1
        ),
        jira=JiraSettings(**jira),  # type: ignore[arg-type]
        jira_oauth=JiraOAuthSettings(
            token_path=tmp_path / "jira-oauth-connection.json",
            state_path=tmp_path / "jira-oauth-state.json",
        ),
        # Process DC env may remain for legacy XOR tests; Test Design routes
        # from Hub edition + vault after #568.
        jira_data_center=JiraDataCenterSettings(
            base_url=base_url,
            token=token,
            state_path=tmp_path / "jira-dc-connection.json",
        ),
    )
    if seed_oauth:
        seed_deployment_oauth_app(
            settings,
            edition="data_center",
            client_id="dc-client",
            client_secret="dc-client-secret",
            redirect_uri="http://127.0.0.1:8000/api/v1/connectors/jira/oauth/callback",
            frontend_redirect="http://localhost:3000/documents",
        )
    if base_url:
        seed_workspace_edition(
            settings,
            edition="data_center",
            base_url=base_url,
            url_provenance="hub_admin",
        )
        if token:
            SqlJiraDataCenterCredentialStore(
                catalog.sql_path,
                crypto=SecretCrypto(master_key=master_key, key_version=1),
            ).save(
                DEFAULT_WORKSPACE_ID,
                JiraDataCenterCredential(
                    credential_type="pat",
                    configured_instance_id=configured_instance_id(base_url),
                    connector_id="jira_dc_conn_1",
                    access_token=None,
                    refresh_token=None,
                    pat=token,
                    access_token_expires_at=None,
                    account_name="Ada",
                    site=None,
                    project_keys=(),
                    last_synced_at=None,
                    last_sync_new=None,
                    last_sync_updated=None,
                    last_sync_unchanged=None,
                    last_sync_removed=None,
                    last_sync_failed=None,
                    reauthorization_required=False,
                ),
            )
    return settings


def dc_store(settings: Settings) -> JiraDataCenterStateStore:
    assert settings.jira_data_center is not None
    return JiraDataCenterStateStore(settings.jira_data_center.state_path)


def hub_dc_test_design_source(
    *,
    base_url: str,
    token: str | None,
    client_factory,
    project_keys: tuple[str, ...] = (),
    reauthorization_required: bool = False,
    settings: Settings | None = None,
    tmp_path: Path | None = None,
):
    """Offline Hub-vault DC Test Design source (no env PAT / JSON state)."""
    from composition.test_design.jira_data_center_source import (
        JiraDataCenterTestDesignSource,
    )
    from domain.jira.data_center_credentials import (
        JiraDataCenterCredentialSecrets,
        JiraDataCenterCredentialView,
    )
    from infrastructure.connectors.jira.data_center import configured_instance_id

    if settings is None:
        if tmp_path is None:
            raise TypeError("hub_dc_test_design_source requires settings or tmp_path")
        settings = dc_settings(
            load_settings(), tmp_path, base_url=base_url, token=None
        )

    instance = configured_instance_id(base_url)
    connected = isinstance(token, str) and bool(token.strip())
    view = (
        None
        if not connected
        else JiraDataCenterCredentialView(
            credential_type="pat",
            configured_instance_id=instance,
            connector_id="jira_dc_conn_1",
            has_secret=True,
            access_token_expires_at=None,
            account_name="Ada",
            site=None,
            project_keys=project_keys,
            last_synced_at=None,
            last_sync_new=None,
            last_sync_updated=None,
            last_sync_unchanged=None,
            last_sync_removed=None,
            last_sync_failed=None,
            reauthorization_required=reauthorization_required,
        )
    )
    secrets = (
        None
        if not connected
        else JiraDataCenterCredentialSecrets(
            access_token=None, refresh_token=None, pat=token
        )
    )

    class _Store:
        workspace_id = DEFAULT_WORKSPACE_ID
        configured_instance_id = instance

        def load(self):
            return view

        def reveal(self):
            return secrets

        def mutate(self, mutator):
            # Offline double: success path clears reauth; reject path is a no-op.
            return mutator(None)

    return JiraDataCenterTestDesignSource(
        settings=settings,
        base_url=base_url,
        credential_store_provider=lambda: _Store(),  # type: ignore[return-value]
        client_factory=client_factory,
        project_keys_provider=lambda: project_keys,
    )


@dataclass
class FakeDataCenterClient:
    """One fake Data Center instance; ``pages`` scripts search responses per project."""

    projects: Mapping[str, Sequence[Mapping[str, object]]] = field(
        default_factory=lambda: {"ENG": [issue("ENG-1")], "OPS": [issue("OPS-1")]}
    )
    site: JiraSite = DC_SITE
    reject: bool = False
    rejected_tokens: set[str] = field(default_factory=set)
    error: Exception | None = None
    server_info_error: Exception | None = None
    myself_error: Exception | None = None
    myself_payload: Mapping[str, object] | None = None
    project_error: Exception | None = None
    pages: Mapping[str, Sequence[JiraIssuePage]] | None = None
    built: list[tuple[str, str]] = field(default_factory=list)
    request_count: int = 0
    _active_token: str | None = None
    _search_calls: dict[str, int] = field(default_factory=dict)

    def factory(self, base_url: str, token: str) -> FakeDataCenterClient:
        self.built.append((base_url, token))
        self._active_token = token
        return self

    def _check(self) -> None:
        self.request_count += 1
        if self.reject:
            raise ConnectorAuthError("rejected")
        if self._active_token is not None and self._active_token in self.rejected_tokens:
            raise ConnectorAuthError("rejected")
        if self.error is not None:
            raise self.error

    def myself(self) -> Mapping[str, object]:
        self._check()
        if self.myself_error is not None:
            raise self.myself_error
        if self.myself_payload is not None:
            return self.myself_payload
        return {"displayName": "Ada Lovelace", "name": "ada"}

    def server_info(self) -> JiraSite:
        self._check()
        if self.server_info_error is not None:
            raise self.server_info_error
        return self.site

    def search_issues(
        self,
        jql: str,
        fields: Sequence[str],
        page_size: int,
        next_page_token: str | None,
    ) -> JiraIssuePage:
        self._check()
        key = jql.split('"')[1]
        if self.pages is not None:
            index = self._search_calls.get(key, 0)
            self._search_calls[key] = index + 1
            return self.pages[key][index]
        issues = tuple(self.projects.get(key, ()))
        return JiraIssuePage(
            issues=issues, next_page_token=None, is_last=True, total=len(issues)
        )

    def list_projects(self, *, start_at: int, max_results: int) -> JiraProjectPage:
        self._check()
        keys = sorted(self.projects)
        chunk = keys[start_at : start_at + max_results]
        is_last = start_at + len(chunk) >= len(keys)
        return JiraProjectPage(
            items=tuple(JiraProject(key=k, name=f"{k} project") for k in chunk),
            is_last=is_last,
            next_start_at=None if is_last else start_at + len(chunk),
        )

    def get_project(self, key: str) -> JiraProject:
        self._check()
        if self.project_error is not None:
            raise self.project_error
        if key not in self.projects:
            raise ConnectorNotFoundError("missing")
        return JiraProject(key=key, name=f"{key} project")
