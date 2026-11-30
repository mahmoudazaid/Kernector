"""Google Drive connection: OAuth grant lifecycle, status, and purges."""

import importlib.util
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NoReturn

from application.errors import (
    ConfigurationError,
    GoogleDriveNotConnectedError,
    GoogleDriveReauthorizationRequiredError,
)
from composition import container as _container
from composition.errors import DocumentOperationError
from composition.google_drive.models import (
    GoogleDriveLastSync,
    GoogleDriveStatus,
)
from domain.errors import VectorStoreError
from domain.google_drive.oauth import (
    DriveOAuthConnection,
    DriveSelectionItem,
    DriveSyncSnapshot,
    WorkspaceDriveSelection,
)
from infrastructure.connectors.google_drive.oauth import (
    GoogleDriveSelectedItem as CompatSelectedItem,
)
from domain.knowledge import (
    CatalogStatus,
    SourceType,
)
from domain.ports import (
    DocumentCatalog,
    VectorStore,
)
from infrastructure.catalog.errors import CatalogError
from infrastructure.config import Settings
from infrastructure.connectors.google_drive.folder import is_drive_folder_id

logger = logging.getLogger(__name__)

DEFAULT_GOOGLE_DRIVE_CONNECTION_ID = "gdc_primary"
GOOGLE_DRIVE_MANAGEMENT_CONTEXT = "company_connection_manage"


@dataclass(frozen=True, slots=True)
class GoogleDriveConnectionView:
    """Compatibility view over shared connection and workspace selection state."""

    connection_id: str
    refresh_token: str
    access_token: str | None
    account_email: str | None
    reauthorization_required: bool
    granted_scopes: frozenset[str]
    account_email_unverified: bool
    folders: tuple[CompatSelectedItem, ...]
    files: tuple[CompatSelectedItem, ...]
    last_synced_at: str | None
    last_sync_new: int | None
    last_sync_updated: int | None
    last_sync_unchanged: int | None
    last_sync_failed: int | None


def _oauth_sqlite_path(settings: Settings) -> Path:
    return settings.google_oauth.token_path.with_suffix(".sqlite")


def _legacy_token_path(settings: Settings) -> Path:
    return settings.google_oauth.token_path


def _remove_legacy_token_file(settings: Settings) -> None:
    path = _legacy_token_path(settings)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning(
            "Failed to remove legacy Google OAuth token file at %s",
            path,
            exc_info=True,
        )


def _load_legacy_connection(settings: Settings):
    from infrastructure.connectors.google_drive.oauth import GoogleOAuthConnectionStore

    return GoogleOAuthConnectionStore(_legacy_token_path(settings)).load()


def _maybe_import_legacy_google_oauth(settings: Settings) -> None:
    from infrastructure.connectors.google_drive.sql_oauth import (
        SqlDriveOAuthConnectionStore,
        SqlWorkspaceDriveSelectionStore,
    )

    sqlite_path = _oauth_sqlite_path(settings)
    connection_store = SqlDriveOAuthConnectionStore(sqlite_path)
    if connection_store.load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID) is not None:
        return

    legacy = _load_legacy_connection(settings)
    if legacy is None:
        return

    imported_connection = DriveOAuthConnection(
        connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
        refresh_token=legacy.refresh_token,
        access_token=legacy.access_token,
        account_email=legacy.account_email,
        reauthorization_required=legacy.reauthorization_required,
        granted_scopes=legacy.granted_scopes,
        account_email_unverified=legacy.account_email_unverified,
    )
    connection_store.save(imported_connection)

    try:
        workspace_id = _container._require_workspace_id(settings)
    except ConfigurationError:
        _remove_legacy_token_file(settings)
        return

    selection_store = SqlWorkspaceDriveSelectionStore(sqlite_path, workspace_id)
    if selection_store.load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID) is None:
        last_sync = None
        if (
            legacy.last_synced_at is not None
            and legacy.last_sync_new is not None
            and legacy.last_sync_updated is not None
            and legacy.last_sync_unchanged is not None
            and legacy.last_sync_failed is not None
        ):
            last_sync = DriveSyncSnapshot(
                synced_at=legacy.last_synced_at,
                new_count=legacy.last_sync_new,
                updated_count=legacy.last_sync_updated,
                unchanged_count=legacy.last_sync_unchanged,
                failed_count=legacy.last_sync_failed,
            )
        selection_store.save(
            WorkspaceDriveSelection(
                connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
                folders=tuple(
                    DriveSelectionItem(id=item.id, name=item.name)
                    for item in legacy.folders
                ),
                files=tuple(
                    DriveSelectionItem(id=item.id, name=item.name)
                    for item in legacy.files
                ),
                last_sync=last_sync,
            )
        )
    _remove_legacy_token_file(settings)


def drive_selection_store(settings: Settings):
    """Return the workspace Drive selection store for the trusted workspace."""
    from infrastructure.connectors.google_drive.sql_oauth import (
        SqlWorkspaceDriveSelectionStore,
    )

    _maybe_import_legacy_google_oauth(settings)
    return SqlWorkspaceDriveSelectionStore(
        _oauth_sqlite_path(settings),
        _container._require_workspace_id(settings),
    )


def _selection_view_from_selection(selection: WorkspaceDriveSelection | None):
    if selection is None or selection.last_sync is None:
        folders = () if selection is None else selection.folders
        files = () if selection is None else selection.files
        return folders, files, None, None, None, None, None
    snapshot = selection.last_sync
    return (
        selection.folders,
        selection.files,
        snapshot.synced_at,
        snapshot.new_count,
        snapshot.updated_count,
        snapshot.unchanged_count,
        snapshot.failed_count,
    )


def _build_connection_view(
    connection: DriveOAuthConnection,
    selection: WorkspaceDriveSelection | None,
) -> GoogleDriveConnectionView:
    (
        folders,
        files,
        last_synced_at,
        last_sync_new,
        last_sync_updated,
        last_sync_unchanged,
        last_sync_failed,
    ) = _selection_view_from_selection(selection)
    return GoogleDriveConnectionView(
        connection_id=connection.connection_id,
        refresh_token=connection.refresh_token,
        access_token=connection.access_token,
        account_email=connection.account_email,
        reauthorization_required=connection.reauthorization_required,
        granted_scopes=frozenset(connection.granted_scopes),
        account_email_unverified=connection.account_email_unverified,
        folders=tuple(CompatSelectedItem(id=item.id, name=item.name) for item in folders),
        files=tuple(CompatSelectedItem(id=item.id, name=item.name) for item in files),
        last_synced_at=last_synced_at,
        last_sync_new=last_sync_new,
        last_sync_updated=last_sync_updated,
        last_sync_unchanged=last_sync_unchanged,
        last_sync_failed=last_sync_failed,
    )


def _is_legacy_connection_store(store) -> bool:
    return store.__class__.__name__ == "GoogleOAuthConnectionStore"


def _is_legacy_state_store(store) -> bool:
    return store.__class__.__name__ == "GoogleOAuthStateStore"


def _is_hub_connection_store(store) -> bool:
    return store.__class__.__name__ == "HubDriveConnectionStore"


def _load_connection_view(
    settings: Settings,
    *,
    connection_store=None,
    selection_store=None,
):
    tokens_store = (
        connection_store if connection_store is not None else drive_connection_store(settings)
    )
    if _is_legacy_connection_store(tokens_store) or _is_hub_connection_store(tokens_store):
        return tokens_store.load()
    connection = tokens_store.load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
    if connection is None:
        return None
    if hasattr(connection, "folders"):
        return connection
    selected_store = (
        selection_store if selection_store is not None else drive_selection_store(settings)
    )
    selection = selected_store.load(connection.connection_id)
    return _build_connection_view(connection, selection)


def _mutate_connection(tokens_store, mutator):
    if _is_legacy_connection_store(tokens_store) or _is_hub_connection_store(tokens_store):
        return tokens_store.mutate(mutator)
    return tokens_store.mutate(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID, mutator)


def _clear_connection(tokens_store, connection_id: str) -> None:
    if _is_legacy_connection_store(tokens_store) or _is_hub_connection_store(tokens_store):
        tokens_store.clear()
        return
    tokens_store.clear(connection_id)


def drive_oauth_ready(settings: Settings) -> bool:
    oauth = settings.google_oauth
    return bool(oauth.client_id and oauth.client_secret and oauth.redirect_uri)


class HubDriveConnectionStore:
    """Composition facade over shared connection + workspace selection stores.

    Preserves the historical load/save/mutate/clear shape used by Drive composition
    and tests while persisting credential and selection fields separately.
    """

    def __init__(self, settings: Settings) -> None:
        from infrastructure.connectors.google_drive.sql_oauth import (
            SqlDriveOAuthConnectionStore,
        )

        self._settings = settings
        _maybe_import_legacy_google_oauth(settings)
        self._connections = SqlDriveOAuthConnectionStore(_oauth_sqlite_path(settings))

    @property
    def connection_id(self) -> str:
        return DEFAULT_GOOGLE_DRIVE_CONNECTION_ID

    def underlying_connection_store(self):
        return self._connections

    def load(self) -> GoogleDriveConnectionView | None:
        connection = self._connections.load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
        if connection is None:
            return None
        try:
            selection = drive_selection_store(self._settings).load(
                DEFAULT_GOOGLE_DRIVE_CONNECTION_ID
            )
        except ConfigurationError:
            selection = None
        return _build_connection_view(connection, selection)

    def save(self, connection) -> GoogleDriveConnectionView:
        return self.mutate(lambda _current: connection)

    def clear(self) -> None:
        self._connections.clear(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
        # Remove legacy JSON before selection-store access so import cannot revive
        # a grant that was just cleared/revoked.
        _remove_legacy_token_file(self._settings)
        try:
            drive_selection_store(self._settings).clear(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
        except ConfigurationError:
            logger.info(
                "Skipping workspace selection cleanup; workspace is not configured"
            )

    def mutate(self, mutator) -> GoogleDriveConnectionView | None:
        current = self.load()
        next_value = mutator(current)
        if next_value is None:
            return current

        from infrastructure.connectors.google_drive.oauth import ConnectionStoreDelete

        if isinstance(next_value, ConnectionStoreDelete):
            self.clear()
            return None

        credential = DriveOAuthConnection(
            connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
            refresh_token=next_value.refresh_token,
            access_token=next_value.access_token,
            account_email=next_value.account_email,
            reauthorization_required=next_value.reauthorization_required,
            granted_scopes=frozenset(next_value.granted_scopes),
            account_email_unverified=bool(
                getattr(next_value, "account_email_unverified", False)
            ),
        )
        self._connections.save(credential)

        folders = tuple(
            DriveSelectionItem(id=item.id, name=item.name)
            for item in getattr(next_value, "folders", ())
        )
        files = tuple(
            DriveSelectionItem(id=item.id, name=item.name)
            for item in getattr(next_value, "files", ())
        )
        last_sync = None
        synced_at = getattr(next_value, "last_synced_at", None)
        if (
            synced_at is not None
            and getattr(next_value, "last_sync_new", None) is not None
            and getattr(next_value, "last_sync_updated", None) is not None
            and getattr(next_value, "last_sync_unchanged", None) is not None
            and getattr(next_value, "last_sync_failed", None) is not None
        ):
            last_sync = DriveSyncSnapshot(
                synced_at=synced_at,
                new_count=next_value.last_sync_new,
                updated_count=next_value.last_sync_updated,
                unchanged_count=next_value.last_sync_unchanged,
                failed_count=next_value.last_sync_failed,
            )
        try:
            drive_selection_store(self._settings).save(
                WorkspaceDriveSelection(
                    connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
                    folders=folders,
                    files=files,
                    last_sync=last_sync,
                )
            )
        except ConfigurationError:
            logger.info(
                "Skipping workspace selection persistence; workspace is not configured"
            )
        return self.load()


def drive_connection_store(settings: Settings) -> HubDriveConnectionStore:
    """Return the composition-facing Drive connection facade (SQL adapters underneath)."""
    return HubDriveConnectionStore(settings)


def _state_store(settings: Settings):
    from infrastructure.connectors.google_drive.sql_oauth import SqlDriveOAuthStateStore

    return SqlDriveOAuthStateStore(
        _oauth_sqlite_path(settings),
        ttl_seconds=settings.google_oauth.state_ttl_seconds,
    )


def _hub_redirect(settings: Settings, *, result: str) -> str:
    base = settings.google_oauth.frontend_redirect
    if base is None:
        origin = (
            settings.http.cors_origins[0]
            if settings.http.cors_origins
            else "http://localhost:3000"
        )
        base = f"{origin.rstrip('/')}/documents"
    separator = "&" if "?" in base else "?"
    return f"{base}{separator}drive={result}"


def google_drive_status(
    settings: Settings,
    *,
    catalog: DocumentCatalog | None = None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
) -> GoogleDriveStatus:
    """Report SA flags plus user OAuth connection metadata.

    Does not import the Google client or load the service-account JSON.
    Catalog I/O failures degrade ``document_count`` to ``0``.

    Args:
        settings (Settings): Loaded environment settings.
        catalog (DocumentCatalog | None): Injected catalog for tests.
        catalog_factory (Callable[[], DocumentCatalog] | None): Lazy catalog
            builder used after the connection is known.

    Returns:
        GoogleDriveStatus: Presentation-safe flags and connection metadata.
    """
    drive = settings.google_drive
    configured = (
        drive.folder_id is not None
        and is_drive_folder_id(drive.folder_id)
        and drive.service_account_file is not None
    )
    available = importlib.util.find_spec("googleapiclient") is not None
    connection = _load_connection_view(settings)
    last_sync = None
    if (
        connection is not None
        and connection.last_synced_at is not None
        and connection.last_sync_new is not None
        and connection.last_sync_updated is not None
        and connection.last_sync_unchanged is not None
        and connection.last_sync_failed is not None
    ):
        last_sync = GoogleDriveLastSync(
            synced_at=connection.last_synced_at,
            new_count=connection.last_sync_new,
            updated_count=connection.last_sync_updated,
            unchanged_count=connection.last_sync_unchanged,
            failed_count=connection.last_sync_failed,
        )
    reauthorization_required = (
        False if connection is None else connection.reauthorization_required
    )
    setup_required = (
        connection is not None
        and not reauthorization_required
        and not connection.folders
        and not connection.files
    )
    if connection is None:
        connection_state = "disconnected"
    elif reauthorization_required:
        connection_state = "reauthorization_required"
    elif setup_required:
        connection_state = "setup_required"
    else:
        connection_state = "ready"
    return GoogleDriveStatus(
        configured=configured,
        available=available,
        connected=connection is not None,
        oauth_ready=drive_oauth_ready(settings),
        account_email=(
            None
            if connection is None or connection.account_email_unverified
            else connection.account_email
        ),
        document_count=_drive_document_count(
            settings,
            connection=connection,
            catalog=catalog,
            catalog_factory=catalog_factory,
        ),
        folder_count=None if connection is None else len(connection.folders),
        last_sync=last_sync,
        reauthorization_required=reauthorization_required,
        setup_required=setup_required,
        connection_state=connection_state,
        sync_scope=None if connection is None else _sync_scope_label(connection),
    )


def _drive_document_count(
    settings: Settings,
    *,
    connection,
    catalog: DocumentCatalog | None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
) -> int:
    if connection is None:
        return 0
    try:
        working = _container.resolve_catalog(
            settings, catalog=catalog, catalog_factory=catalog_factory
        )
        return working.count(
            source_type=SourceType.GOOGLE_DRIVE,
            status=CatalogStatus.READY,
        )
    except (
        CatalogError,
        ConfigurationError,
        DocumentOperationError,
        OSError,
        ValueError,
    ):
        logger.warning("Drive document count unavailable", exc_info=True)
        return 0


def _sync_scope_label(connection) -> str | None:
    folders = len(connection.folders)
    files = len(connection.files)
    if folders == 0 and files == 0:
        return None
    parts: list[str] = []
    if folders:
        parts.append(f"{folders} folder" + ("" if folders == 1 else "s"))
    if files:
        parts.append(f"{files} file" + ("" if files == 1 else "s"))
    return " + ".join(parts)


def start_google_drive_oauth(
    settings: Settings,
    *,
    user_id: str,
    workspace_id: str,
    state_store=None,
) -> str:
    """Issue CSRF state and return Google's authorization URL.

    When the OAuth client is missing, return the Hub URL with ``drive=unconfigured``
    so a browser GET never lands on a JSON problem page.

    Args:
        settings (Settings): Loaded environment settings.
        user_id: Trusted principal id bound into OAuth state (#447).
        workspace_id: Trusted workspace id bound into OAuth state (#447).
        state_store: Injected state store for tests.

    Returns:
        str: Google authorization URL, or the Knowledge Hub error redirect.
    """
    if not drive_oauth_ready(settings):
        return _hub_redirect(settings, result="unconfigured")
    from infrastructure.connectors.google_drive.oauth import authorization_url

    store = state_store if state_store is not None else _state_store(settings)
    if _is_legacy_state_store(store):
        state = store.issue(user_id=user_id, workspace_id=workspace_id)
    else:
        state = store.issue(
            user_id=user_id,
            connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
            management_context=GOOGLE_DRIVE_MANAGEMENT_CONTEXT,
        )
    return authorization_url(
        settings.google_oauth,
        state=state,
        include_drive_file="software-delivery" in settings.domain_tools.enabled_packs,
    )


def complete_google_drive_oauth(
    settings: Settings,
    *,
    state: str | None,
    code: str | None,
    error: str | None,
    user_id: str,
    workspace_id: str,
    state_store=None,
    connection_store=None,
    gateway=None,
) -> str:
    """Validate callback query params, persist the grant, return the Hub URL.

    Args:
        settings (Settings): Loaded environment settings.
        state (str | None): CSRF token from Google.
        code (str | None): Authorization code from Google.
        error (str | None): Provider error such as ``access_denied``.
        user_id: Trusted principal id required to consume OAuth state (#447).
        workspace_id: Trusted workspace id required to consume OAuth state (#447).
        state_store: Injected state store for tests.
        connection_store: Injected connection store for tests.
        gateway: Injected Google token gateway for tests.

    Returns:
        str: Knowledge Hub URL with a non-sensitive ``drive=`` result.
    """
    if error == "access_denied":
        return _hub_redirect(settings, result="denied")
    store = state_store if state_store is not None else _state_store(settings)
    if _is_legacy_state_store(store):
        valid_state = store.consume(state, user_id=user_id, workspace_id=workspace_id)
    else:
        valid_state = store.consume(
            state,
            user_id=user_id,
            connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
            management_context=GOOGLE_DRIVE_MANAGEMENT_CONTEXT,
        )
    if not valid_state:
        return _hub_redirect(settings, result="invalid_state")
    if error or not code:
        return _hub_redirect(settings, result="error")
    if not drive_oauth_ready(settings):
        return _hub_redirect(settings, result="error")
    from infrastructure.connectors.google_drive.oauth import (
        GoogleOAuthConnection,
        GoogleOAuthError,
        HttpGoogleOAuthGateway,
    )

    oauth_gateway = gateway if gateway is not None else HttpGoogleOAuthGateway(
        settings.google_oauth
    )
    tokens_store = (
        connection_store if connection_store is not None else drive_connection_store(settings)
    )
    try:
        grant = oauth_gateway.exchange_code(code)
        email = oauth_gateway.fetch_account_email(grant.access_token)

        def _next(existing):
            probe_failed = email is None
            keep_scope = (
                existing is not None
                and not probe_failed
                and existing.account_email == email
            )
            account_email = (
                existing.account_email
                if probe_failed and existing is not None
                else email
            )
            if _is_hub_connection_store(tokens_store):
                return GoogleDriveConnectionView(
                    connection_id=DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
                    refresh_token=grant.refresh_token,
                    access_token=grant.access_token,
                    account_email=account_email,
                    reauthorization_required=False,
                    granted_scopes=frozenset(grant.granted_scopes),
                    account_email_unverified=probe_failed,
                    folders=() if not keep_scope else existing.folders,
                    files=() if not keep_scope else existing.files,
                    last_synced_at=None if not keep_scope else existing.last_synced_at,
                    last_sync_new=None if not keep_scope else existing.last_sync_new,
                    last_sync_updated=(
                        None if not keep_scope else existing.last_sync_updated
                    ),
                    last_sync_unchanged=(
                        None if not keep_scope else existing.last_sync_unchanged
                    ),
                    last_sync_failed=None if not keep_scope else existing.last_sync_failed,
                )
            return GoogleOAuthConnection(
                refresh_token=grant.refresh_token,
                access_token=grant.access_token,
                account_email=account_email,
                last_synced_at=None if not keep_scope else existing.last_synced_at,
                last_sync_new=None if not keep_scope else existing.last_sync_new,
                last_sync_updated=None if not keep_scope else existing.last_sync_updated,
                last_sync_unchanged=(
                    None if not keep_scope else existing.last_sync_unchanged
                ),
                last_sync_failed=None if not keep_scope else existing.last_sync_failed,
                reauthorization_required=False,
                folders=() if not keep_scope else existing.folders,
                files=() if not keep_scope else existing.files,
                account_email_unverified=probe_failed,
                granted_scopes=grant.granted_scopes,
            )

        _mutate_connection(tokens_store, _next)
    except GoogleOAuthError:
        return _hub_redirect(settings, result="error")
    return _hub_redirect(settings, result="connected")


def disconnect_google_drive_oauth(
    settings: Settings,
    *,
    connection_store=None,
    gateway=None,
    catalog: DocumentCatalog | None = None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
    vector_store: VectorStore | None = None,
    vector_store_factory: Callable[[], VectorStore] | None = None,
) -> None:
    """Revoke the stored refresh token, delete the local grant, and purge docs.

    Synced Google Drive catalog rows are removed from the catalog and vector store.

    Args:
        settings (Settings): Loaded environment settings.
        connection_store: Injected connection store for tests.
        gateway: Injected Google token gateway for tests.
        catalog (DocumentCatalog | None): Injected catalog for tests.
        catalog_factory (Callable[[], DocumentCatalog] | None): Lazy catalog.
        vector_store (VectorStore | None): Injected store for tests.
        vector_store_factory (Callable[[], VectorStore] | None): Lazy store.

    Raises:
        GoogleDriveNotConnectedError: No stored grant.
    """
    tokens_store = (
        connection_store if connection_store is not None else drive_connection_store(settings)
    )
    connection = _load_connection_view(settings, connection_store=tokens_store)
    if connection is None:
        raise GoogleDriveNotConnectedError("Google Drive is not connected")
    from infrastructure.connectors.google_drive.oauth import HttpGoogleOAuthGateway

    oauth_gateway = gateway if gateway is not None else HttpGoogleOAuthGateway(
        settings.google_oauth
    )
    oauth_gateway.revoke(connection.refresh_token)
    connection_id = getattr(
        connection, "connection_id", DEFAULT_GOOGLE_DRIVE_CONNECTION_ID
    )
    _clear_connection(tokens_store, connection_id)
    purge_google_drive_docs(
        settings,
        catalog=catalog,
        catalog_factory=catalog_factory,
        vector_store=vector_store,
        vector_store_factory=vector_store_factory,
    )


def require_drive_grant(settings: Settings, *, connection_store=None):
    """Load a usable Hub Drive grant, or raise a typed connection error."""
    tokens_store = (
        connection_store if connection_store is not None else drive_connection_store(settings)
    )
    connection = _load_connection_view(settings, connection_store=tokens_store)
    if connection is None:
        raise GoogleDriveNotConnectedError("Google Drive is not connected")
    if connection.reauthorization_required:
        raise GoogleDriveReauthorizationRequiredError(
            "Google Drive authorization was revoked"
        )
    return tokens_store, connection


def require_drive_export_grant(settings: Settings, *, connection_store=None):
    """Require a Drive grant that includes ``drive.file`` for outbound writes.

    Missing ``drive.file`` is a local precondition — it raises without mutating
    a still-valid readonly grant.
    """
    from infrastructure.connectors.google_drive.oauth import DRIVE_FILE_SCOPE

    tokens_store, connection = require_drive_grant(
        settings, connection_store=connection_store
    )
    if DRIVE_FILE_SCOPE not in connection.granted_scopes:
        raise GoogleDriveReauthorizationRequiredError(
            "Google Drive authorization was revoked"
        )
    return tokens_store, connection


def mark_drive_reauth(tokens_store, error: BaseException) -> NoReturn:
    """Persist ``reauthorization_required`` and raise the typed Hub error."""
    _mutate_connection(
        tokens_store,
        lambda current: None
        if current is None
        else replace(current, reauthorization_required=True),
    )
    raise GoogleDriveReauthorizationRequiredError(
        "Google Drive authorization was revoked"
    ) from error


def purge_google_drive_docs(
    settings: Settings,
    *,
    source_ids: frozenset[str] | None = None,
    catalog: DocumentCatalog | None = None,
    catalog_factory: Callable[[], DocumentCatalog] | None = None,
    vector_store: VectorStore | None = None,
    vector_store_factory: Callable[[], VectorStore] | None = None,
) -> None:
    """Delete Google Drive catalog+vector rows.

    When ``source_ids`` is None, every Drive row is removed. Otherwise only
    rows whose ``source_id`` is in ``source_ids`` are removed.
    """
    working = _container.resolve_catalog(
        settings, catalog=catalog, catalog_factory=catalog_factory
    )
    targets = [
        row
        for row in working.all()
        if row.reference.source_type == SourceType.GOOGLE_DRIVE
        and (source_ids is None or row.reference.source_id in source_ids)
    ]
    if not targets:
        return

    get_store = _container.lazy_vector_store(
        settings,
        vector_store=vector_store,
        vector_store_factory=vector_store_factory,
    )
    store = get_store()
    from composition.artifact.container import remove_artifact_descriptors

    try:
        for row in targets:
            store.delete_source(row.reference)
            working.delete(row.reference)
        remove_artifact_descriptors(
            settings, tuple(row.reference for row in targets)
        )
    except CatalogError as error:
        raise DocumentOperationError(str(error)) from error
    except VectorStoreError as error:
        raise DocumentOperationError(str(error)) from error


def after_google_drive_document_deleted(settings: Settings, file_id: str) -> None:
    """Drop ``file_id`` from saved file roots after a Drive catalog delete."""
    store = drive_selection_store(settings)
    current = store.load(DEFAULT_GOOGLE_DRIVE_CONNECTION_ID)
    if current is None:
        return
    store.save(
        replace(
            current,
            files=tuple(item for item in current.files if item.id != file_id),
        )
    )
