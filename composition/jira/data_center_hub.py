"""Jira Data Center Hub credential composition (#452).

Explicit Hub mode: workspace-scoped SQL store only. Never falls back to
``JIRA_DC_TOKEN`` / JSON state. Env mode remains in ``data_center.py``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TypeVar

from application.contracts import ConnectorSyncResponse
from application.errors import (
    ConfigurationError,
    InputRejectedError,
    JiraDataCenterCredentialsRejectedError,
    JiraDataCenterHubCredentialModeError,
    JiraDataCenterInstanceRebindRequiredError,
    JiraNotConnectedError,
    JiraReauthorizationRequiredError,
    JiraSelectionRequiredError,
    JiraSetupRequiredError,
)
from application.sync_connector import SyncConnectorDocuments
from composition import container as _container
from composition.errors import (
    DocumentOperationError,
    JiraConnectorError,
    JiraConnectorSyncError,
    JiraIssueLimitExceededError,
)
from composition.jira.cloud import (
    JiraProjectItem,
    JiraProjectPage,
    JiraSelection,
    JiraSiteItem,
    JiraStatus,
    _is_auth_failure,
    _last_sync,
    _normalize_project_keys,
    _purge_jira_docs,
)
from domain.errors import ConnectorError, ConnectorNotFoundError, VectorStoreError
from domain.jira.data_center_credentials import (
    JiraDataCenterCredential,
    JiraDataCenterCredentialSecrets,
    JiraDataCenterCredentialView,
    JiraDataCenterSite,
)
from domain.knowledge import CatalogStatus, SourceType
from domain.ports import DocumentCatalog, VectorStore
from infrastructure.catalog.errors import CatalogError
from infrastructure.config import Settings
from infrastructure.connectors.jira.data_center import configured_instance_id

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

_REQUEST_MESSAGE = "The Jira request failed."
_SETUP_MESSAGE = "Set JIRA_DC_BASE_URL to a reachable Jira Data Center for Hub connect."
_NOT_JIRA_MESSAGE = "The configured Jira Data Center URL is not a Jira REST API."
_REJECTED_MESSAGE = "Jira Data Center rejected the Hub credential. Reconnect from the Hub."
_SYNC_MESSAGE = "The Jira connector sync failed."
_ISSUE_LIMIT_MESSAGE = "The selected Jira projects exceed the configured issue limit."
_REBIND_MESSAGE = (
    "JIRA_DC_BASE_URL changed. Purge the Hub credential and reconnect "
    "for this workspace."
)
_REAUTH_MESSAGE = "Reconnect Jira Data Center from the Hub."


@dataclass(frozen=True, slots=True)
class JiraDataCenterHubOAuthStart:
    """Authorize inputs for Hub OAuth (no HTTP route in #452)."""

    state: str
    configured_instance_id: str
    connector_id: str
    authorize_url: str


@dataclass(frozen=True, slots=True)
class JiraDataCenterOAuthGrant:
    """Token exchange result injected by #348 / tests."""

    access_token: str
    refresh_token: str | None
    expires_in: float | None = None
    account_name: str | None = None


def _require_hub_instance(settings: Settings) -> str:
    dc = settings.jira_data_center
    if dc is None or not dc.base_url:
        raise JiraSetupRequiredError(_SETUP_MESSAGE)
    return configured_instance_id(dc.base_url)


def _catalog_sqlite_path(settings: Settings):
    path = settings.document_catalog.sql_path
    if path is None:
        raise ConfigurationError("DOCUMENT_CATALOG_SQL_PATH is required for Hub credentials")
    return path


def _hub_crypto(settings: Settings):
    from infrastructure.providers.secret_crypto import (
        SecretCryptoError,
        secret_crypto_from_vault_settings,
    )

    vault = settings.credential_vault
    try:
        return secret_crypto_from_vault_settings(vault.master_key, vault.key_version)
    except SecretCryptoError as error:
        raise ConfigurationError(
            "credential vault master key is required for Jira Data Center Hub credentials"
        ) from error


def hub_credential_store(settings: Settings, *, crypto=None):
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterCredentialStore,
    )

    return SqlJiraDataCenterCredentialStore(
        _catalog_sqlite_path(settings),
        crypto=crypto if crypto is not None else _hub_crypto(settings),
    )


def hub_oauth_state_store(settings: Settings, *, ttl_seconds: int | None = None):
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterOAuthStateStore,
    )

    ttl = ttl_seconds
    if ttl is None:
        ttl = settings.jira_oauth.state_ttl_seconds if settings.jira_oauth else 600
    return SqlJiraDataCenterOAuthStateStore(
        _catalog_sqlite_path(settings),
        ttl_seconds=ttl,
    )


class WorkspaceBoundJiraDataCenterCredentialStore:
    """Bind Hub credential store to trusted workspace + configured instance."""

    def __init__(
        self,
        store,
        workspace_id: str,
        configured_instance_id: str,
    ) -> None:
        self._store = store
        self.workspace_id = workspace_id
        self.configured_instance_id = configured_instance_id

    def load(self) -> JiraDataCenterCredentialView | None:
        view = self._store.load(self.workspace_id)
        if view is None:
            return None
        if view.configured_instance_id != self.configured_instance_id:
            raise JiraDataCenterInstanceRebindRequiredError(_REBIND_MESSAGE)
        return view

    def reveal(self) -> JiraDataCenterCredentialSecrets | None:
        view = self.load()
        if view is None:
            return None
        try:
            return self._store.reveal(self.workspace_id)
        except RuntimeError as error:
            if _is_decrypt_failure(error):
                raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE) from error
            raise

    def save(self, credential: JiraDataCenterCredential) -> JiraDataCenterCredentialView:
        if credential.configured_instance_id != self.configured_instance_id:
            raise JiraDataCenterInstanceRebindRequiredError(_REBIND_MESSAGE)
        return self._store.save(self.workspace_id, credential)

    def clear(self) -> bool:
        return self._store.clear(self.workspace_id)

    def clear_secrets(self) -> JiraDataCenterCredentialView | None:
        """Discard ciphertext without decrypting; preserve selection metadata.

        Runs ``load()`` first so a ``configured_instance_id`` mismatch still
        raises rebind instead of wiping the foreign-instance row.
        """
        if self.load() is None:
            return None
        return self._store.clear_secrets(self.workspace_id)

    def mutate(self, mutator) -> JiraDataCenterCredentialView | None:
        def _wrapped(current: JiraDataCenterCredential | None):
            if current is not None and (
                current.configured_instance_id != self.configured_instance_id
            ):
                raise JiraDataCenterInstanceRebindRequiredError(_REBIND_MESSAGE)
            return mutator(current)

        try:
            return self._store.mutate(self.workspace_id, _wrapped)
        except RuntimeError as error:
            if _is_decrypt_failure(error):
                raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE) from error
            raise


def _is_decrypt_failure(error: BaseException) -> bool:
    text = str(error).lower()
    return "decrypt" in text or "aad" in text or "authentication" in text


def bound_hub_credential_store(
    settings: Settings,
    *,
    workspace_id: str,
    credential_store=None,
    crypto=None,
) -> WorkspaceBoundJiraDataCenterCredentialStore:
    instance = _require_hub_instance(settings)
    store = (
        credential_store
        if credential_store is not None
        else hub_credential_store(settings, crypto=crypto)
    )
    if isinstance(store, WorkspaceBoundJiraDataCenterCredentialStore):
        return store
    return WorkspaceBoundJiraDataCenterCredentialStore(store, workspace_id, instance)


def _dc_site_item(site: JiraDataCenterSite | None) -> JiraSiteItem | None:
    if site is None:
        return None
    return JiraSiteItem(instance_id=site.instance_id, name=site.name, url=site.site_url)


def _expires_at(expires_in: float | None) -> float | None:
    if expires_in is None:
        return None
    import time

    return time.time() + float(expires_in)


def _hub_client(settings: Settings, token: str, client_factory):
    dc = settings.jira_data_center
    assert dc is not None and dc.base_url is not None
    if client_factory is not None:
        return client_factory(dc.base_url, token)
    from infrastructure.connectors.jira import data_center

    return data_center.HttpJiraDataCenterClient(dc.base_url, token)


def _bearer_from_secrets(
    view: JiraDataCenterCredentialView,
    secrets: JiraDataCenterCredentialSecrets,
) -> str:
    if view.credential_type == "pat":
        if not secrets.pat:
            raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE)
        return secrets.pat
    if not secrets.access_token:
        raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE)
    return secrets.access_token


def _mark_rejected(store: WorkspaceBoundJiraDataCenterCredentialStore) -> None:
    store.mutate(
        lambda current: None
        if current is None
        else replace(
            current,
            access_token=None,
            refresh_token=None,
            pat=None,
            access_token_expires_at=None,
            reauthorization_required=True,
        )
    )


def authenticated_hub_call(
    store: WorkspaceBoundJiraDataCenterCredentialStore,
    operation: Callable[[], _T],
) -> _T:
    """Run ``operation``; mark only the owning Hub row on auth failure."""
    try:
        result = operation()
    except ConnectorError as error:
        if not _is_auth_failure(error):
            raise
        _mark_rejected(store)
        raise JiraDataCenterCredentialsRejectedError(_REJECTED_MESSAGE) from error
    store.mutate(
        lambda current: replace(current, reauthorization_required=False)
        if current is not None and current.reauthorization_required
        else None
    )
    return result


def _probe_candidate_server_info(client):
    """Validate a candidate token without mutating the stored Hub row."""
    try:
        return client.server_info()
    except ConnectorError as error:
        if _is_auth_failure(error):
            raise JiraDataCenterCredentialsRejectedError(_REJECTED_MESSAGE) from error
        if isinstance(error, ConnectorNotFoundError):
            raise JiraSetupRequiredError(_NOT_JIRA_MESSAGE) from error
        raise JiraConnectorError(_REQUEST_MESSAGE) from error


def _apply_live_site_on_connect(
    *,
    previous: JiraDataCenterCredential | JiraDataCenterCredentialView | None,
    live_site: JiraDataCenterSite,
    settings: Settings,
    workspace_id: str,
    catalog: DocumentCatalog | None,
    catalog_factory,
    vector_store: VectorStore | None,
    vector_store_factory,
) -> tuple[JiraDataCenterSite, tuple[str, ...]]:
    """Keep selection only when the live server identity is unchanged.

    A changed ``serverId`` clears project keys and purges this connector's
    documents so later sync/selection guards still see the switch.
    """
    if previous is None or previous.site is None:
        keys = () if previous is None else previous.project_keys
        return live_site, keys
    if previous.site.instance_id == live_site.instance_id:
        return live_site, previous.project_keys
    _purge_jira_docs(
        settings,
        connector_id=previous.connector_id,
        catalog=catalog,
        catalog_factory=catalog_factory,
        vector_store=vector_store,
        vector_store_factory=vector_store_factory,
        workspace_id=workspace_id,
    )
    return live_site, ()


def refuse_env_token_fallback() -> None:
    """Guard used by tests/docs: Hub mode must never read ``JIRA_DC_TOKEN``."""
    raise JiraDataCenterHubCredentialModeError(
        "Hub Data Center credentials do not fall back to JIRA_DC_TOKEN"
    )


def start_hub_oauth(
    settings: Settings,
    *,
    user_id: str,
    workspace_id: str,
    connector_id: str | None = None,
    state_store=None,
    credential_store=None,
    crypto=None,
) -> JiraDataCenterHubOAuthStart:
    """Issue OAuth state bound to workspace + configured instance + connector."""
    from infrastructure.connectors.jira.oauth import new_jira_connector_id

    instance = _require_hub_instance(settings)
    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    existing = None
    try:
        existing = tokens.load()
    except JiraDataCenterInstanceRebindRequiredError:
        raise
    connector = connector_id or (
        existing.connector_id if existing is not None else new_jira_connector_id()
    )
    states = state_store if state_store is not None else hub_oauth_state_store(settings)
    nonce = states.issue(
        user_id=user_id,
        workspace_id=workspace_id,
        configured_instance_id=instance,
        connector_id=connector,
    )
    base = settings.jira_data_center.base_url.rstrip("/")  # type: ignore[union-attr]
    return JiraDataCenterHubOAuthStart(
        state=nonce,
        configured_instance_id=instance,
        connector_id=connector,
        authorize_url=f"{base}/rest/oauth2/latest/authorize",
    )


def complete_hub_oauth(
    settings: Settings,
    *,
    state: str | None,
    code: str | None,
    user_id: str,
    workspace_id: str,
    connector_id: str,
    grant: JiraDataCenterOAuthGrant,
    state_store=None,
    credential_store=None,
    crypto=None,
    client_factory=None,
    catalog: DocumentCatalog | None = None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
    vector_store: VectorStore | None = None,
    vector_store_factory: Callable[[], VectorStore] | None = None,
) -> JiraDataCenterCredentialView:
    """Consume OAuth state and persist an encrypted OAuth Hub grant."""
    instance = _require_hub_instance(settings)
    states = state_store if state_store is not None else hub_oauth_state_store(settings)
    if not states.consume(
        state,
        user_id=user_id,
        workspace_id=workspace_id,
        configured_instance_id=instance,
        connector_id=connector_id,
    ):
        raise InputRejectedError("Invalid or expired Jira Data Center OAuth state.")
    if not code:
        raise InputRejectedError("Jira Data Center OAuth code is required.")
    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    try:
        previous = tokens.load()
    except JiraDataCenterInstanceRebindRequiredError:
        raise

    client = _hub_client(settings, grant.access_token, client_factory)
    try:
        live = client.server_info()
    except ConnectorError as error:
        if _is_auth_failure(error):
            raise JiraDataCenterCredentialsRejectedError(_REJECTED_MESSAGE) from error
        dc = settings.jira_data_center
        assert dc is not None and dc.base_url is not None
        if previous is not None and previous.site is not None:
            live_site = previous.site
            project_keys = previous.project_keys
        else:
            live_site = JiraDataCenterSite(
                instance_id=instance,
                site_url=dc.base_url,
                name=dc.base_url,
            )
            project_keys = () if previous is None else previous.project_keys
    else:
        live_site, project_keys = _apply_live_site_on_connect(
            previous=previous,
            live_site=JiraDataCenterSite(
                instance_id=live.instance_id,
                site_url=live.site_url,
                name=live.name,
            ),
            settings=settings,
            workspace_id=workspace_id,
            catalog=catalog,
            catalog_factory=catalog_factory,
            vector_store=vector_store,
            vector_store_factory=vector_store_factory,
        )

    credential = JiraDataCenterCredential(
        credential_type="oauth",
        configured_instance_id=instance,
        connector_id=connector_id,
        access_token=grant.access_token,
        refresh_token=grant.refresh_token,
        access_token_expires_at=_expires_at(grant.expires_in),
        account_name=grant.account_name,
        site=live_site,
        project_keys=project_keys,
        reauthorization_required=False,
    )
    return tokens.save(credential)


def submit_hub_pat(
    settings: Settings,
    *,
    workspace_id: str,
    pat: str,
    credential_store=None,
    crypto=None,
    client_factory=None,
    catalog: DocumentCatalog | None = None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
    vector_store: VectorStore | None = None,
    vector_store_factory: Callable[[], VectorStore] | None = None,
) -> JiraDataCenterCredentialView:
    """Validate PAT once, encrypt, and return a public view (secret never returned)."""
    from infrastructure.connectors.jira.oauth import new_jira_connector_id

    instance = _require_hub_instance(settings)
    if not isinstance(pat, str) or not pat.strip():
        raise InputRejectedError("Personal Access Token is required.")
    token = pat.strip()
    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    previous = tokens.load()
    connector_id = (
        previous.connector_id
        if previous is not None and previous.connector_id
        else new_jira_connector_id()
    )
    client = _hub_client(settings, token, client_factory)
    live = _probe_candidate_server_info(client)
    live_site = JiraDataCenterSite(
        instance_id=live.instance_id,
        site_url=live.site_url,
        name=live.name,
    )
    site, project_keys = _apply_live_site_on_connect(
        previous=previous,
        live_site=live_site,
        settings=settings,
        workspace_id=workspace_id,
        catalog=catalog,
        catalog_factory=catalog_factory,
        vector_store=vector_store,
        vector_store_factory=vector_store_factory,
    )
    view = tokens.save(
        JiraDataCenterCredential(
            credential_type="pat",
            configured_instance_id=instance,
            connector_id=connector_id,
            pat=token,
            site=site,
            project_keys=project_keys,
            account_name=None,
            reauthorization_required=False,
        )
    )
    assert not hasattr(view, "pat")
    return view


def validate_hub_credential(
    settings: Settings,
    *,
    workspace_id: str,
    credential_store=None,
    crypto=None,
    client_factory=None,
) -> JiraDataCenterCredentialView:
    """Probe the Hub credential; never falls back to env token."""
    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    view = tokens.load()
    if view is None:
        raise JiraNotConnectedError("Jira Data Center is not connected for this workspace")
    if view.reauthorization_required or not view.has_secret:
        raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE)
    secrets = tokens.reveal()
    assert secrets is not None
    bearer = _bearer_from_secrets(view, secrets)
    client = _hub_client(settings, bearer, client_factory)
    try:
        authenticated_hub_call(tokens, client.server_info)
    except JiraDataCenterCredentialsRejectedError:
        raise
    except ConnectorError as error:
        raise JiraConnectorError(_REQUEST_MESSAGE) from error
    refreshed = tokens.load()
    assert refreshed is not None
    return refreshed


def hub_status(
    settings: Settings,
    *,
    workspace_id: str,
    catalog: DocumentCatalog | None = None,
    catalog_factory=None,
    credential_store=None,
    crypto=None,
) -> JiraStatus:
    """Report Hub connection status without secrets or env-token fallback."""
    import importlib.util

    available = importlib.util.find_spec("httpx") is not None
    dc = settings.jira_data_center
    if dc is None or not dc.base_url:
        return JiraStatus(
            available=available,
            oauth_ready=False,
            setup_required=True,
            connection_state="setup_required",
            mode="data_center",
        )
    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    try:
        view = tokens.load()
    except JiraDataCenterInstanceRebindRequiredError:
        return JiraStatus(
            available=available,
            oauth_ready=True,
            setup_required=True,
            reauthorization_required=True,
            connection_state="reauthorization_required",
            mode="data_center",
        )
    if view is None:
        return JiraStatus(
            available=available,
            oauth_ready=True,
            setup_required=True,
            connection_state="setup_required",
            mode="data_center",
        )
    undecryptable = False
    if view.has_secret and not view.reauthorization_required:
        try:
            tokens.reveal()
        except JiraReauthorizationRequiredError:
            # Read-only: do not clear ciphertext on a temporary vault misconfig.
            undecryptable = True
    if undecryptable or view.reauthorization_required or not view.has_secret:
        connection_state = "reauthorization_required"
    elif not view.project_keys:
        connection_state = "setup_required"
    else:
        connection_state = "ready"
    site = _dc_site_item(view.site)
    scope = (
        f"{site.name} · {', '.join(view.project_keys)}"
        if site is not None and view.project_keys
        else None
    )
    document_count = 0
    if view.connector_id:
        try:
            working = _container.resolve_catalog(
                settings, catalog=catalog, catalog_factory=catalog_factory
            )
            document_count = sum(
                1
                for row in working.all()
                if row.reference.source_type == SourceType.JIRA
                and row.connector_id == view.connector_id
                and row.status == CatalogStatus.READY
            )
        except (
            CatalogError,
            ConfigurationError,
            DocumentOperationError,
            OSError,
            ValueError,
        ):
            logger.warning("Jira document count unavailable", exc_info=True)
    return JiraStatus(
        available=available,
        oauth_ready=True,
        connected=(
            view.has_secret
            and not view.reauthorization_required
            and not undecryptable
        ),
        site=site,
        project_keys=view.project_keys,
        document_count=document_count,
        last_sync=_last_sync(view),
        reauthorization_required=(
            undecryptable or view.reauthorization_required or not view.has_secret
        ),
        setup_required=connection_state != "ready",
        connection_state=connection_state,
        sync_scope=scope,
        mode="data_center",
    )


def hub_put_selection(
    settings: Settings,
    *,
    workspace_id: str,
    project_keys,
    credential_store=None,
    crypto=None,
    client_factory=None,
    catalog: DocumentCatalog | None = None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
    vector_store: VectorStore | None = None,
    vector_store_factory: Callable[[], VectorStore] | None = None,
) -> JiraSelection:
    """Validate and save project selection on the Hub credential row."""
    from infrastructure.connectors.jira.issue_documents import project_source_id_prefix
    from infrastructure.connectors.jira.oauth import new_jira_connector_id

    keys = _normalize_project_keys(project_keys)
    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    view = tokens.load()
    if view is None or not view.has_secret or view.reauthorization_required:
        raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE)
    secrets = tokens.reveal()
    assert secrets is not None
    bearer = _bearer_from_secrets(view, secrets)
    previous_site = view.site
    previous_connector = view.connector_id
    previous_keys = view.project_keys
    site = previous_site
    if keys:
        client = _hub_client(settings, bearer, client_factory)

        def _validate():
            resolved = client.server_info()
            try:
                return resolved, tuple(client.get_project(key).key for key in keys)
            except ConnectorError as error:
                if _is_auth_failure(error):
                    raise
                raise InputRejectedError(
                    "A selected Jira project is inaccessible."
                ) from error

        try:
            live, keys = authenticated_hub_call(tokens, _validate)
        except JiraDataCenterCredentialsRejectedError:
            raise
        except ConnectorNotFoundError as error:
            raise JiraSetupRequiredError(_NOT_JIRA_MESSAGE) from error
        except ConnectorError as error:
            raise JiraConnectorError(_REQUEST_MESSAGE) from error
        site = JiraDataCenterSite(
            instance_id=live.instance_id,
            site_url=live.site_url,
            name=live.name,
        )

    def _apply(current):
        if current is None:
            return None
        return replace(
            current,
            connector_id=current.connector_id or new_jira_connector_id(),
            site=site,
            project_keys=keys,
        )

    saved = tokens.mutate(_apply)
    assert saved is not None
    switched = (
        previous_site is not None
        and site is not None
        and previous_site.instance_id != site.instance_id
    )

    def _purge(source_id_prefixes: tuple[str, ...] | None = None) -> None:
        _purge_jira_docs(
            settings,
            connector_id=previous_connector,
            catalog=catalog,
            catalog_factory=catalog_factory,
            vector_store=vector_store,
            vector_store_factory=vector_store_factory,
            source_id_prefixes=source_id_prefixes,
            workspace_id=workspace_id,
        )

    if switched:
        _purge()
    elif previous_site is not None:
        dropped = tuple(
            project_source_id_prefix(previous_site.instance_id, key)
            for key in previous_keys
            if key not in keys
        )
        if dropped:
            _purge(dropped)
    return JiraSelection(
        site=_dc_site_item(saved.site),
        project_keys=saved.project_keys,
        connector_id=saved.connector_id,
    )


def hub_sync(
    settings: Settings,
    *,
    workspace_id: str,
    catalog: DocumentCatalog | None = None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
    vector_store: VectorStore | None = None,
    vector_store_factory: Callable[[], VectorStore] | None = None,
    credential_store=None,
    crypto=None,
    client_factory=None,
) -> ConnectorSyncResponse:
    """Sync using Hub credentials only (no env token fallback)."""
    from datetime import datetime, timezone

    from infrastructure.connectors.jira.connector import JiraKnowledgeConnector
    from infrastructure.connectors.jira.errors import (
        JiraIssueLimitExceededError as _InfraIssueLimitExceededError,
    )
    from infrastructure.connectors.jira.issue_documents import JiraIssueConfig
    from infrastructure.connectors.jira.oauth import new_jira_connector_id
    from infrastructure.connectors.jira.wiki import wiki_to_markdown

    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    view = tokens.load()
    if view is None or not view.project_keys:
        raise JiraSelectionRequiredError("Select Jira projects before syncing.")
    if view.reauthorization_required or not view.has_secret:
        raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE)
    secrets = tokens.reveal()
    assert secrets is not None
    bearer = _bearer_from_secrets(view, secrets)
    client = _hub_client(settings, bearer, client_factory)
    try:
        live = authenticated_hub_call(tokens, client.server_info)
    except JiraDataCenterCredentialsRejectedError:
        raise
    except ConnectorError as error:
        raise JiraConnectorSyncError(_SYNC_MESSAGE) from error
    site = JiraDataCenterSite(
        instance_id=live.instance_id,
        site_url=live.site_url,
        name=live.name,
    )
    if view.site is None or view.site.instance_id != site.instance_id:
        tokens.mutate(
            lambda current: None
            if current is None
            else replace(current, site=site, project_keys=())
        )
        _purge_jira_docs(
            settings,
            connector_id=view.connector_id,
            catalog=catalog,
            catalog_factory=catalog_factory,
            vector_store=vector_store,
            vector_store_factory=vector_store_factory,
            workspace_id=workspace_id,
        )
        raise JiraSelectionRequiredError(
            "The Jira Data Center instance changed. Select projects again."
        )
    saved = tokens.mutate(
        lambda current: None
        if current is None or current.connector_id
        else replace(current, connector_id=new_jira_connector_id())
    )
    connector_id = (saved or view).connector_id
    assert connector_id is not None
    working = _container.resolve_catalog(
        settings, catalog=catalog, catalog_factory=catalog_factory
    )
    get_store = _container.lazy_vector_store(
        settings, vector_store=vector_store, vector_store_factory=vector_store_factory
    )
    config = JiraIssueConfig(
        site=live,
        project_keys=view.project_keys,
        connector_id=connector_id,
        include_comments=settings.jira.include_comments,
        page_size=settings.jira.page_size,
        max_issues=settings.jira.max_issues,
        render_text=wiki_to_markdown,
        deployment="data_center",
    )
    from composition.artifact.container import build_artifact_sync

    fully_listed_scopes = frozenset(
        {
            f"jira:{site.instance_id}:project:{project_key}"
            for project_key in view.project_keys
        }
    )
    sync_documents = SyncConnectorDocuments(
        connector=JiraKnowledgeConnector(client, config),
        catalog=working,
        ingest_factory=lambda: _container.build_ingest_knowledge(
            settings, vector_store=get_store()
        ),
        processing_profile=_container.build_processing_profile(settings),
        reconcile_missing=True,
        reconcile_source_types=frozenset({SourceType.JIRA}),
        reconcile_source_id_prefixes=frozenset({f"{site.instance_id}/"}),
        vector_store_factory=get_store,
        artifact_sync=build_artifact_sync(settings, workspace_id=workspace_id),
        identity_store=_container.build_source_identity_store(
            settings, workspace_id=workspace_id
        ),
        connector_id=connector_id,
        fully_listed_scopes=fully_listed_scopes,
    )
    try:
        result = authenticated_hub_call(tokens, sync_documents.execute)
    except _InfraIssueLimitExceededError as error:
        raise JiraIssueLimitExceededError(_ISSUE_LIMIT_MESSAGE) from error
    except (ConnectorError, CatalogError, VectorStoreError) as error:
        raise JiraConnectorSyncError(_SYNC_MESSAGE) from error
    synced_at = datetime.now(timezone.utc).isoformat()
    tokens.mutate(
        lambda current: None
        if current is None
        else replace(
            current,
            last_synced_at=synced_at,
            last_sync_new=result.ingested_count,
            last_sync_updated=(
                result.updated_count
                + result.metadata_updated_count
                + result.restored_count
            ),
            last_sync_unchanged=result.skipped_count,
            last_sync_removed=result.removed_count,
            last_sync_failed=result.failed_count,
        )
    )
    return result


def hub_reconnect(
    settings: Settings,
    *,
    workspace_id: str,
    credential_store=None,
    crypto=None,
) -> JiraDataCenterCredentialView | None:
    """Atomic reconnect: clear secrets and set reauth while preserving selection.

    Does not decrypt existing ciphertext, so a rotated vault key can still
    enter reconnect without disconnecting.
    """
    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    return tokens.clear_secrets()


def hub_disconnect(
    settings: Settings,
    *,
    workspace_id: str,
    credential_store=None,
    state_store=None,
    crypto=None,
    catalog: DocumentCatalog | None = None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
    vector_store: VectorStore | None = None,
    vector_store_factory: Callable[[], VectorStore] | None = None,
) -> None:
    """Retry-safe disconnect: clear Hub credential, OAuth state, and docs."""
    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    view = None
    try:
        view = tokens.load()
    except JiraDataCenterInstanceRebindRequiredError:
        # Still clear the mismatched row by workspace key.
        underlying = credential_store or hub_credential_store(settings, crypto=crypto)
        if isinstance(underlying, WorkspaceBoundJiraDataCenterCredentialStore):
            underlying = underlying._store
        view_raw = underlying.load(workspace_id)
        view = view_raw
        underlying.clear(workspace_id)
        if view_raw is not None:
            states = (
                state_store if state_store is not None else hub_oauth_state_store(settings)
            )
            states.clear_for_connection(
                workspace_id=workspace_id,
                configured_instance_id=view_raw.configured_instance_id,
                connector_id=view_raw.connector_id,
            )
            _purge_jira_docs(
                settings,
                connector_id=view_raw.connector_id,
                catalog=catalog,
                catalog_factory=catalog_factory,
                vector_store=vector_store,
                vector_store_factory=vector_store_factory,
                workspace_id=workspace_id,
            )
        return
    if view is None:
        return
    connector_id = view.connector_id
    configured = view.configured_instance_id
    tokens.clear()
    states = state_store if state_store is not None else hub_oauth_state_store(settings)
    states.clear_for_connection(
        workspace_id=workspace_id,
        configured_instance_id=configured,
        connector_id=connector_id,
    )
    _purge_jira_docs(
        settings,
        connector_id=connector_id,
        catalog=catalog,
        catalog_factory=catalog_factory,
        vector_store=vector_store,
        vector_store_factory=vector_store_factory,
        workspace_id=workspace_id,
    )


def rebind_purge_hub(
    settings: Settings,
    *,
    workspace_id: str,
    credential_store=None,
    state_store=None,
    crypto=None,
    catalog: DocumentCatalog | None = None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
    vector_store: VectorStore | None = None,
    vector_store_factory: Callable[[], VectorStore] | None = None,
) -> None:
    """Explicit purge when admin URL / configured instance changes."""
    hub_disconnect(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        state_store=state_store,
        crypto=crypto,
        catalog=catalog,
        catalog_factory=catalog_factory,
        vector_store=vector_store,
        vector_store_factory=vector_store_factory,
    )
