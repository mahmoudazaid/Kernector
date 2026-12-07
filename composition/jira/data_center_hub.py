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
    JiraInsecureBaseUrlError,
    JiraNotConnectedError,
    JiraOAuthAppNotConfiguredError,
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
_SETUP_MESSAGE = (
    "Configure a Data Center base URL for this workspace before Hub connect."
)
_NOT_JIRA_MESSAGE = "The configured Jira Data Center URL is not a Jira REST API."
_REJECTED_MESSAGE = "Jira Data Center rejected the Hub credential. Reconnect from the Hub."
_SYNC_MESSAGE = "The Jira connector sync failed."
_ISSUE_LIMIT_MESSAGE = "The selected Jira projects exceed the configured issue limit."
_REBIND_MESSAGE = (
    "Workspace Data Center base URL changed. Purge the Hub credential and reconnect "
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


def _hub_base_url(settings: Settings, *, workspace_id: str) -> str:
    """Return the persisted workspace Data Center base URL (not process env)."""
    from composition.jira.edition import resolve_workspace_jira_base_url

    base_url = resolve_workspace_jira_base_url(settings, workspace_id=workspace_id)
    if not base_url:
        raise JiraSetupRequiredError(_SETUP_MESSAGE)
    return base_url


def _require_hub_instance(settings: Settings, *, workspace_id: str) -> str:
    return configured_instance_id(_hub_base_url(settings, workspace_id=workspace_id))


def _require_env_hub_instance(settings: Settings) -> str:
    """Instance id from process ``JIRA_DC_BASE_URL`` (Stories B/C until cutover)."""
    dc = settings.jira_data_center
    if dc is None or not dc.base_url:
        raise ConfigurationError(
            "JIRA_DC_BASE_URL is required for env-bound Hub credential access"
        )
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


def hub_credential_present(settings: Settings, workspace_id: str) -> bool:
    """Whether the workspace has a Hub DC credential row (vault key not needed)."""
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        jira_dc_credential_exists,
    )

    return jira_dc_credential_exists(_catalog_sqlite_path(settings), workspace_id)


def hub_oauth_state_store(
    settings: Settings,
    *,
    ttl_seconds: int | None = None,
    crypto=None,
):
    from infrastructure.connectors.jira.sql_data_center_credentials import (
        SqlJiraDataCenterOAuthStateStore,
    )

    ttl = ttl_seconds
    if ttl is None:
        ttl = settings.jira_oauth.state_ttl_seconds if settings.jira_oauth else 600
    return SqlJiraDataCenterOAuthStateStore(
        _catalog_sqlite_path(settings),
        ttl_seconds=ttl,
        crypto=crypto if crypto is not None else _hub_crypto(settings),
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
    """Bind Hub credentials to the persisted workspace Data Center URL."""
    instance = _require_hub_instance(settings, workspace_id=workspace_id)
    store = (
        credential_store
        if credential_store is not None
        else hub_credential_store(settings, crypto=crypto)
    )
    if isinstance(store, WorkspaceBoundJiraDataCenterCredentialStore):
        return store
    return WorkspaceBoundJiraDataCenterCredentialStore(store, workspace_id, instance)


def bound_env_hub_credential_store(
    settings: Settings,
    *,
    workspace_id: str,
    credential_store=None,
    crypto=None,
) -> WorkspaceBoundJiraDataCenterCredentialStore:
    """Bind Hub credentials to the process env instance (B/C non-reroute).

    Test Design / configured_connectors still talk to ``JIRA_DC_BASE_URL``.
    Binding here to the env instance refuses workspace-URL credentials when
    they diverge, instead of silently treating Hub project keys as env-local.
    """
    instance = _require_env_hub_instance(settings)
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


def _hub_client(
    settings: Settings, token: str, client_factory, *, workspace_id: str
):
    base_url = _hub_base_url(settings, workspace_id=workspace_id)
    if client_factory is not None:
        return client_factory(base_url, token)
    from infrastructure.connectors.jira import data_center

    return data_center.HttpJiraDataCenterClient(base_url, token)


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


_DEFAULT_OAUTH_MARGIN_SECONDS = 30.0
# Sync listings can outlast a near-expiry access token; refresh earlier.
_SYNC_OAUTH_MARGIN_SECONDS = 900.0


def _oauth_access_expired(
    view: JiraDataCenterCredentialView, *, margin_seconds: float = _DEFAULT_OAUTH_MARGIN_SECONDS
) -> bool:
    import time

    if view.credential_type != "oauth":
        return False
    expires = view.access_token_expires_at
    if expires is None:
        return False
    return float(expires) <= time.time() + margin_seconds


def _refresh_hub_oauth(
    store: WorkspaceBoundJiraDataCenterCredentialStore,
    *,
    settings: Settings,
    oauth_gateway=None,
) -> str:
    """Refresh outside the SQLite write lock; persist rotated tokens atomically.

    Never falls back to PAT or ``JIRA_DC_TOKEN``. Invalid grant marks only this
    workspace ``reauthorization_required``. Transient failures leave credentials.
    """
    from infrastructure.connectors.jira.data_center_oauth import (
        JiraDataCenterOAuthGateway,
        JiraDataCenterOAuthInvalidGrantError,
        JiraDataCenterOAuthTransportError,
    )

    view = store.load()
    if view is None or view.credential_type != "oauth":
        raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE)
    secrets = store.reveal()
    if secrets is None or not secrets.refresh_token:
        raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE)
    refresh_token = secrets.refresh_token
    from application.errors import JiraOAuthAppNotConfiguredError
    from composition.jira.oauth_app import (
        dc_oauth_settings_from_resolved,
        require_deployment_jira_oauth_app,
    )

    try:
        app = require_deployment_jira_oauth_app(settings, edition="data_center")
    except (JiraOAuthAppNotConfiguredError, ConfigurationError):
        raise JiraSetupRequiredError(_SETUP_MESSAGE) from None
    base_url = _hub_base_url(settings, workspace_id=store.workspace_id)
    gateway = oauth_gateway or JiraDataCenterOAuthGateway(
        base_url=base_url, oauth=dc_oauth_settings_from_resolved(app)
    )
    try:
        grant = gateway.refresh(refresh_token)
    except JiraDataCenterOAuthInvalidGrantError as error:
        # Concurrent winner may have already rotated away from ``refresh_token``.
        def _on_invalid(current):
            if current is None or current.credential_type != "oauth":
                return None
            if (
                current.refresh_token is not None
                and current.refresh_token != refresh_token
                and current.access_token
            ):
                return current
            return replace(
                current,
                access_token=None,
                refresh_token=None,
                pat=None,
                access_token_expires_at=None,
                reauthorization_required=True,
            )

        saved = store.mutate(_on_invalid)
        if (
            saved is not None
            and saved.has_secret
            and not saved.reauthorization_required
        ):
            winner = store.reveal()
            assert winner is not None and winner.access_token
            return winner.access_token
        raise JiraDataCenterCredentialsRejectedError(_REJECTED_MESSAGE) from error
    except JiraDataCenterOAuthTransportError as error:
        raise JiraConnectorError(_REQUEST_MESSAGE) from error

    def _apply(current):
        if current is None or current.credential_type != "oauth":
            return None
        # Concurrent refresher: keep a newer rotated pair already stored.
        if (
            current.refresh_token is not None
            and current.refresh_token != refresh_token
            and current.access_token
        ):
            return current
        return replace(
            current,
            access_token=grant.access_token,
            refresh_token=grant.refresh_token or current.refresh_token,
            access_token_expires_at=_expires_at(grant.expires_in),
            reauthorization_required=False,
        )

    saved = store.mutate(_apply)
    if saved is None:
        raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE)
    refreshed = store.reveal()
    assert refreshed is not None and refreshed.access_token
    return refreshed.access_token


def resolve_hub_bearer_token(
    store: WorkspaceBoundJiraDataCenterCredentialStore,
    *,
    settings: Settings,
    oauth_gateway=None,
    margin_seconds: float = _DEFAULT_OAUTH_MARGIN_SECONDS,
) -> str:
    """Return a Hub bearer, refreshing OAuth access tokens that are expired."""
    view = store.load()
    if view is None or not view.has_secret or view.reauthorization_required:
        raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE)
    secrets = store.reveal()
    assert secrets is not None
    if view.credential_type == "oauth" and (
        _oauth_access_expired(view, margin_seconds=margin_seconds)
        or not secrets.access_token
    ):
        return _refresh_hub_oauth(
            store, settings=settings, oauth_gateway=oauth_gateway
        )
    return _bearer_from_secrets(view, secrets)


def with_hub_bearer(
    store: WorkspaceBoundJiraDataCenterCredentialStore,
    *,
    settings: Settings,
    client_factory=None,
    oauth_gateway=None,
    margin_seconds: float = _DEFAULT_OAUTH_MARGIN_SECONDS,
    operation: Callable[[object], _T],
) -> _T:
    """Run ``operation(client)`` with refresh-on-expiry and one auth-failure retry."""
    view = store.load()
    if view is None or not view.has_secret or view.reauthorization_required:
        raise JiraReauthorizationRequiredError(_REAUTH_MESSAGE)
    credential_type = view.credential_type
    bearer = resolve_hub_bearer_token(
        store,
        settings=settings,
        oauth_gateway=oauth_gateway,
        margin_seconds=margin_seconds,
    )

    def _run(token: str) -> _T:
        client = _hub_client(
            settings, token, client_factory, workspace_id=store.workspace_id
        )
        return operation(client)

    try:
        result = _run(bearer)
    except ConnectorError as error:
        if not _is_auth_failure(error):
            raise
        if credential_type != "oauth":
            _mark_rejected(store)
            raise JiraDataCenterCredentialsRejectedError(_REJECTED_MESSAGE) from error
        try:
            new_bearer = _refresh_hub_oauth(
                store, settings=settings, oauth_gateway=oauth_gateway
            )
        except JiraDataCenterCredentialsRejectedError:
            raise
        try:
            result = _run(new_bearer)
        except ConnectorError as retry_error:
            if _is_auth_failure(retry_error):
                _mark_rejected(store)
                raise JiraDataCenterCredentialsRejectedError(
                    _REJECTED_MESSAGE
                ) from retry_error
            raise
    store.mutate(
        lambda current: replace(current, reauthorization_required=False)
        if current is not None and current.reauthorization_required
        else None
    )
    return result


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


def _account_name_from_myself(payload: object) -> str | None:
    if not isinstance(payload, dict):
        return None
    for key in ("displayName", "name", "emailAddress"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _probe_candidate_myself(client) -> str | None:
    """Prove the candidate credential authenticates a user; do not mutate Hub rows."""
    try:
        payload = client.myself()
    except ConnectorError as error:
        if _is_auth_failure(error):
            raise JiraDataCenterCredentialsRejectedError(_REJECTED_MESSAGE) from error
        if isinstance(error, ConnectorNotFoundError):
            raise JiraSetupRequiredError(_NOT_JIRA_MESSAGE) from error
        raise JiraConnectorError(_REQUEST_MESSAGE) from error
    return _account_name_from_myself(payload)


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

    base_url = _hub_base_url(settings, workspace_id=workspace_id)
    instance = configured_instance_id(base_url)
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
    from infrastructure.connectors.jira.data_center_oauth import (
        authorization_url,
        generate_pkce_pair,
    )

    states = (
        state_store
        if state_store is not None
        else hub_oauth_state_store(settings, crypto=crypto)
    )
    from application.errors import JiraOAuthAppNotConfiguredError
    from composition.jira.oauth_app import (
        dc_oauth_settings_from_resolved,
        require_deployment_jira_oauth_app,
    )

    try:
        app = require_deployment_jira_oauth_app(settings, edition="data_center")
    except (JiraOAuthAppNotConfiguredError, ConfigurationError) as error:
        raise JiraSetupRequiredError(_SETUP_MESSAGE) from error
    code_verifier, code_challenge = generate_pkce_pair()
    nonce = states.issue(
        user_id=user_id,
        workspace_id=workspace_id,
        configured_instance_id=instance,
        connector_id=connector,
        code_verifier=code_verifier,
    )
    authorize = authorization_url(
        base_url=base_url,
        oauth=dc_oauth_settings_from_resolved(app),
        state=nonce,
        code_challenge=code_challenge,
    )
    return JiraDataCenterHubOAuthStart(
        state=nonce,
        configured_instance_id=instance,
        connector_id=connector,
        authorize_url=authorize,
    )


def complete_hub_oauth(
    settings: Settings,
    *,
    state: str | None,
    code: str | None,
    user_id: str,
    workspace_id: str,
    grant: JiraDataCenterOAuthGrant,
    connector_id: str | None = None,
    state_store=None,
    credential_store=None,
    crypto=None,
    client_factory=None,
    catalog: DocumentCatalog | None = None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
    vector_store: VectorStore | None = None,
    vector_store_factory: Callable[[], VectorStore] | None = None,
) -> JiraDataCenterCredentialView:
    """Consume OAuth state and persist an encrypted OAuth Hub grant.

    ``connector_id`` is recovered from the consumed transaction when omitted;
    callers must not trust a client-supplied connector id over the state row.
    """
    instance = _require_hub_instance(settings, workspace_id=workspace_id)
    states = (
        state_store
        if state_store is not None
        else hub_oauth_state_store(settings, crypto=crypto)
    )
    transaction = states.consume(
        state,
        user_id=user_id,
        workspace_id=workspace_id,
        configured_instance_id=instance,
    )
    if transaction is None:
        raise InputRejectedError("Invalid or expired Jira Data Center OAuth state.")
    if not code:
        raise InputRejectedError("Jira Data Center OAuth code is required.")
    resolved_connector_id = transaction.connector_id
    if connector_id is not None and connector_id != resolved_connector_id:
        raise InputRejectedError("Invalid or expired Jira Data Center OAuth state.")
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

    client = _hub_client(
        settings,
        grant.access_token,
        client_factory,
        workspace_id=workspace_id,
    )
    account_name = grant.account_name or _probe_candidate_myself(client)
    live = _probe_candidate_server_info(client)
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
        connector_id=resolved_connector_id,
        access_token=grant.access_token,
        refresh_token=grant.refresh_token,
        access_token_expires_at=_expires_at(grant.expires_in),
        account_name=account_name,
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
    """Validate PAT via ``/myself`` then ``serverInfo``; never persist on failure."""
    from infrastructure.connectors.jira.oauth import new_jira_connector_id

    instance = _require_hub_instance(settings, workspace_id=workspace_id)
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
    client = _hub_client(
        settings,
        token,
        client_factory,
        workspace_id=workspace_id,
    )
    account_name = _probe_candidate_myself(client)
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
            account_name=account_name,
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
    oauth_gateway=None,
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
    try:
        with_hub_bearer(
            tokens,
            settings=settings,
            client_factory=client_factory,
            oauth_gateway=oauth_gateway,
            operation=lambda client: client.server_info(),
        )
    except JiraDataCenterCredentialsRejectedError:
        raise
    except ConnectorError as error:
        raise JiraConnectorError(_REQUEST_MESSAGE) from error
    refreshed = tokens.load()
    assert refreshed is not None
    return refreshed


def _raw_workspace_dc_base_url(settings: Settings, *, workspace_id: str) -> str | None:
    """Read the stored DC URL without the HTTPS gate (status / recovery only)."""
    from composition.jira.edition import _default_config_store

    config = _default_config_store(settings).get(workspace_id)
    if config is None or config.edition != "data_center" or not config.base_url:
        return None
    return config.base_url.strip()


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
    from composition.jira.oauth_app import deployment_jira_oauth_ready

    oauth_ready = deployment_jira_oauth_ready(settings, edition="data_center")
    insecure_url = False
    try:
        _hub_base_url(settings, workspace_id=workspace_id)
    except JiraInsecureBaseUrlError:
        # Keep the stored credential visible so Disconnect + HTTP warning render;
        # outbound Hub actions still fail closed via the HTTPS gate (#570).
        insecure_url = True
    except (InputRejectedError, JiraSetupRequiredError):
        # Workspace URL may be absent until an admin saves configuration; Hub
        # PAT connect remains available and never falls back to JIRA_DC_*.
        return JiraStatus(
            available=available,
            oauth_ready=oauth_ready,
            pat_connect_available=True,
            setup_required=True,
            connection_state="setup_required",
            edition="data_center",
        )
    pat_connect_available = True
    if insecure_url:
        raw_url = _raw_workspace_dc_base_url(settings, workspace_id=workspace_id)
        if not raw_url:
            return JiraStatus(
                available=available,
                oauth_ready=oauth_ready,
                pat_connect_available=True,
                setup_required=True,
                connection_state="setup_required",
                edition="data_center",
            )
        store = (
            credential_store
            if credential_store is not None
            else hub_credential_store(settings, crypto=crypto)
        )
        if isinstance(store, WorkspaceBoundJiraDataCenterCredentialStore):
            tokens = store
        else:
            tokens = WorkspaceBoundJiraDataCenterCredentialStore(
                store, workspace_id, configured_instance_id(raw_url)
            )
    else:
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
            oauth_ready=oauth_ready,
            pat_connect_available=pat_connect_available,
            setup_required=True,
            reauthorization_required=True,
            connection_state="reauthorization_required",
            edition="data_center",
        )
    if view is None:
        return JiraStatus(
            available=available,
            oauth_ready=oauth_ready,
            pat_connect_available=pat_connect_available,
            setup_required=True,
            connection_state="setup_required",
            edition="data_center",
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
        oauth_ready=oauth_ready,
        pat_connect_available=pat_connect_available,
        connected=(
            view.has_secret
            and not view.reauthorization_required
            and not undecryptable
        ),
        account_name=view.account_name,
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
        edition="data_center",
    )


def hub_get_selection(
    settings: Settings,
    *,
    workspace_id: str,
    credential_store=None,
    crypto=None,
) -> JiraSelection:
    """Return the Hub-saved site and project keys for this workspace."""
    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    view = tokens.load()
    if view is None:
        raise JiraNotConnectedError("Jira Data Center is not connected for this workspace")
    return JiraSelection(
        site=_dc_site_item(view.site),
        project_keys=view.project_keys,
        connector_id=view.connector_id,
    )


def hub_list_projects(
    settings: Settings,
    *,
    workspace_id: str,
    start_at: int = 0,
    credential_store=None,
    crypto=None,
    client_factory=None,
    oauth_gateway=None,
) -> JiraProjectPage:
    """List projects on the Hub-connected Data Center instance."""
    if start_at < 0:
        raise InputRejectedError("start_at must be zero or greater.")
    tokens = bound_hub_credential_store(
        settings,
        workspace_id=workspace_id,
        credential_store=credential_store,
        crypto=crypto,
    )
    page_size = settings.jira.page_size

    def _list(client):
        return client.list_projects(start_at=start_at, max_results=page_size)

    try:
        page = with_hub_bearer(
            tokens,
            settings=settings,
            client_factory=client_factory,
            oauth_gateway=oauth_gateway,
            operation=_list,
        )
    except JiraDataCenterCredentialsRejectedError:
        raise
    except ConnectorError as error:
        raise JiraConnectorError(_REQUEST_MESSAGE) from error
    return JiraProjectPage(
        items=tuple(JiraProjectItem(key=p.key, name=p.name) for p in page.items),
        next_start_at=None if page.is_last else page.next_start_at,
    )


def hub_put_selection(
    settings: Settings,
    *,
    workspace_id: str,
    project_keys,
    credential_store=None,
    crypto=None,
    client_factory=None,
    oauth_gateway=None,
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
    previous_site = view.site
    previous_connector = view.connector_id
    previous_keys = view.project_keys
    site = previous_site
    if keys:

        def _validate(client):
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
            live, keys = with_hub_bearer(
                tokens,
                settings=settings,
                client_factory=client_factory,
                oauth_gateway=oauth_gateway,
                operation=_validate,
            )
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
    oauth_gateway=None,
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
    try:
        live = with_hub_bearer(
            tokens,
            settings=settings,
            client_factory=client_factory,
            oauth_gateway=oauth_gateway,
            operation=lambda client: client.server_info(),
        )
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

    def _run_sync(sync_client: object) -> ConnectorSyncResponse:
        return SyncConnectorDocuments(
            connector=JiraKnowledgeConnector(sync_client, config),
            catalog=working,
            ingest_factory=lambda: _container.build_ingest_knowledge(
                settings, vector_store=get_store(), workspace_id=workspace_id
            ),
            processing_profile=_container.build_processing_profile(
                settings, workspace_id=workspace_id
            ),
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
        ).execute()

    try:
        # Rebuild the client on auth failure so mid-sync expiry refreshes once
        # instead of wiping the refresh token via ``authenticated_hub_call``.
        result = with_hub_bearer(
            tokens,
            settings=settings,
            client_factory=client_factory,
            oauth_gateway=oauth_gateway,
            margin_seconds=_SYNC_OAUTH_MARGIN_SECONDS,
            operation=_run_sync,
        )
    except JiraDataCenterCredentialsRejectedError:
        raise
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


def _clear_hub_credential_by_workspace(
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
    """Clear Hub credential/state/docs by workspace key (no HTTPS gate)."""
    underlying = credential_store or hub_credential_store(settings, crypto=crypto)
    if isinstance(underlying, WorkspaceBoundJiraDataCenterCredentialStore):
        underlying = underlying._store
    view_raw = underlying.load(workspace_id)
    underlying.clear(workspace_id)
    if view_raw is None:
        return
    states = state_store if state_store is not None else hub_oauth_state_store(settings)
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
    try:
        tokens = bound_hub_credential_store(
            settings,
            workspace_id=workspace_id,
            credential_store=credential_store,
            crypto=crypto,
        )
    except JiraInsecureBaseUrlError:
        # Local cleanup must still work so admins can leave legacy http:// and
        # save an HTTPS URL (#570 recovery).
        _clear_hub_credential_by_workspace(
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
        return
    view = None
    try:
        view = tokens.load()
    except JiraDataCenterInstanceRebindRequiredError:
        # Still clear the mismatched row by workspace key.
        _clear_hub_credential_by_workspace(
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
