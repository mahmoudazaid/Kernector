"""FastAPI dependencies for the HTTP presentation adapter."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Protocol

from fastapi import Depends, HTTPException, Request

from application.contracts import ConnectorSyncResponse
from application.manage_documents import CreateResult, OnDuplicate
from application.progress.read import GetOperationProgress, MembershipReader
from application.runtime_settings import GetRuntimeSettings, ProbeOllamaStatus
from application.run_tool_agent import ClearAgentThread
from composition.auth import (
    NoActiveMembershipError,
    ResolvedSession,
    TrustedWorkspaceSelectionRequiredError,
    bootstrap_workspace_id_from_settings,
    build_auth_store,
    is_active_system_admin,
    process_bound_workspace_id_from_settings,
    resolve_caller_for_principal,
    resolve_session,
)
from composition import (
    SUPPORTED_UPLOAD_SUFFIXES,
    ClarificationContextStore,
    GoogleDriveBrowseItem,
    GoogleDriveBrowsePage,
    GoogleDriveSelection,
    GoogleDriveSelectedItem,
    GoogleDriveStatus,
    GitHubProjectPage,
    GitHubRepoPage,
    GitHubSelection,
    GitHubStatus,
    GroundedAsk,
    JiraProjectPage,
    JiraSelection,
    JiraSiteItem,
    JiraStatus,
    Settings,
    ShortTermMemoryRuntime,
    browse_google_drive_items,
    create_google_drive_folder,
    build_document_catalog,
    build_prompt_repository,
    build_probe_ollama_status,
    build_runtime_settings,
    build_short_term_memory_runtime,
    build_tool_augmented_ask,
    build_vector_store,
    create_uploaded_document,
    delete_uploaded_document,
    complete_github_oauth,
    complete_google_drive_oauth,
    disconnect_github_oauth,
    disconnect_google_drive_oauth,
    get_github_selection,
    get_google_drive_selection,
    get_uploaded_document_content,
    github_status,
    google_drive_status,
    list_github_projects,
    list_github_repositories,
    list_uploaded_document_chunks,
    list_uploaded_documents,
    load_runtime_settings,
    put_github_selection,
    put_google_drive_selection,
    update_document_version,
    start_github_oauth,
    start_google_drive_oauth,
    sync_github_oauth,
    sync_google_drive_oauth,
    complete_jira_oauth,
    disconnect_jira_oauth,
    get_jira_selection,
    jira_status,
    list_jira_projects,
    list_jira_sites,
    put_jira_selection,
    put_jira_site,
    start_jira_oauth,
    sync_jira_oauth,
)
from composition.progress import ProgressRuntime, build_progress_runtime
from composition.test_design.facade import SourceLocatorView, TestDesignFacade
from domain.knowledge import (
    CatalogDocument,
    ChunkPage,
    SourceReference,
    UploadPayload,
)
from domain.ports import DocumentCatalog, PromptRepository, VectorStore
from domain.project.access import ProjectAccessCaller
from presentation.http.audit_bridge import (
    emit_oauth_callback_audit,
    emit_workspace_audit,
)
from presentation.http.schemas import ChatRuntimeRequest


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Resolve runtime settings once per process through composition.

    Process-cached settings load: avoids re-running ``configure_logging`` /
    ``load_dotenv(override=False)`` on every FastAPI request.
    """
    return load_runtime_settings()


def get_trusted_caller(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> ProjectAccessCaller:
    """Resolve membership-backed caller before product dependencies (#447/#448).

    Raises:
        HTTPException: 401 when unauthenticated; 403 when authenticated but
            without a usable trusted workspace selection/membership.
    """
    store = build_auth_store(settings)
    resolved = resolve_session(
        store, settings.auth, request.cookies.get(settings.auth.cookie_name)
    )
    if resolved is None:
        raise HTTPException(
            status_code=401, detail="Authentication is required."
        )
    try:
        bootstrap = bootstrap_workspace_id_from_settings(settings)
        # Keep preferred-env fallback until the web client has a workspace
        # picker that calls PUT /api/v1/me/workspace (#448).
        preferred = process_bound_workspace_id_from_settings(settings)
        caller = resolve_caller_for_principal(
            resolved.principal,
            store,
            session_selected_workspace_id=resolved.selected_workspace_id,
            bootstrap_workspace_id=bootstrap,
            preferred_workspace_id=preferred,
            membership_independent=is_active_system_admin(
                store, resolved.principal.user_id
            ),
        )
    except NoActiveMembershipError as error:
        raise HTTPException(
            status_code=403,
            detail="Workspace membership is required.",
        ) from error
    except TrustedWorkspaceSelectionRequiredError as error:
        raise HTTPException(
            status_code=403,
            detail="Workspace selection is required.",
        ) from error
    remember_trusted_caller(request, caller)
    return caller


TrustedCallerDep = Annotated[ProjectAccessCaller, Depends(get_trusted_caller)]

_TRUSTED_CALLER_STATE = "kernector_trusted_caller"


def remember_trusted_caller(request: Request, caller: ProjectAccessCaller) -> None:
    """Keep the resolved caller on the request for operation tracking (#322).

    Tracking reuses the exact caller the business dependency authorized, so it
    never resolves the session a second time and never changes POST outcomes.
    """
    setattr(request.state, _TRUSTED_CALLER_STATE, caller)


def trusted_caller_from_request(request: Request) -> ProjectAccessCaller | None:
    """Return the caller resolved earlier in this request, if any."""
    caller = getattr(request.state, _TRUSTED_CALLER_STATE, None)
    return caller if isinstance(caller, ProjectAccessCaller) else None


@lru_cache(maxsize=1)
def get_progress_runtime() -> ProgressRuntime:
    """Process-wide progress ledger, lifecycle, and read policy (ADR 0019)."""
    return build_progress_runtime(get_settings())


def get_progress_memberships(
    settings: Annotated[Settings, Depends(get_settings)],
) -> MembershipReader:
    """Current membership lookup consulted on every progress read."""
    return build_auth_store(settings)


def get_operation_progress_reader(
    memberships: Annotated[MembershipReader, Depends(get_progress_memberships)],
) -> GetOperationProgress:
    """Progress read use case on the process ledger (ADR 0019 §7)."""
    from composition.auth.authorization import is_active_system_admin

    return get_progress_runtime().get_operation_progress(
        memberships,
        membership_independent=lambda uid: is_active_system_admin(memberships, uid),
    )


OperationProgressReaderDep = Annotated[
    GetOperationProgress, Depends(get_operation_progress_reader)
]


def get_authenticated_session(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> ResolvedSession:
    """Resolve an authenticated session without requiring Workspace selection (#465)."""
    resolved = resolve_session(
        build_auth_store(settings),
        settings.auth,
        request.cookies.get(settings.auth.cookie_name),
    )
    if resolved is None:
        raise HTTPException(
            status_code=401, detail="Authentication is required."
        )
    return resolved


AuthenticatedSessionDep = Annotated[ResolvedSession, Depends(get_authenticated_session)]


def require_process_bound_workspace(
    caller: ProjectAccessCaller,
    settings: Settings,
) -> str:
    """Require trusted workspace equals env-bound catalog workspace (#449 pending).

    Connector OAuth/sync/purge paths stay process-bound until grant stores are
    workspace-scoped. Raises 403 when the trusted caller workspace differs.
    """
    bound = process_bound_workspace_id_from_settings(settings)
    if bound is None or caller.workspace_id != bound:
        emit_workspace_audit(
            settings,
            caller,
            action="authz.deny",
            resource_kind="workspace",
            resource_id=caller.workspace_id,
            outcome="denied",
            resource_in_trusted_workspace=True,
        )
        raise HTTPException(
            status_code=403,
            detail="Workspace is not available on this service.",
        )
    return bound


_vector_stores: dict[str, VectorStore] = {}
_document_catalogs: dict[str, DocumentCatalog] = {}


def get_vector_store_for(workspace_id: str) -> VectorStore:
    """Process-cached DualWrite/Chroma bound to exact *workspace_id* (#448)."""
    store = _vector_stores.get(workspace_id)
    if store is None:
        store = build_vector_store(get_settings(), workspace_id=workspace_id)
        _vector_stores[workspace_id] = store
    return store


def get_document_catalog_for(workspace_id: str) -> DocumentCatalog:
    """Process-cached catalog bound to exact *workspace_id* (#448)."""
    catalog = _document_catalogs.get(workspace_id)
    if catalog is None:
        catalog = build_document_catalog(
            get_settings(), workspace_id=workspace_id
        )
        _document_catalogs[workspace_id] = catalog
    return catalog


def invalidate_vector_store_cache(workspace_id: str | None = None) -> None:
    """Drop cached DualWrite/BM25 for one workspace, or all workspaces."""
    if workspace_id is None:
        _vector_stores.clear()
        return
    _vector_stores.pop(workspace_id, None)


def invalidate_document_catalog_cache(workspace_id: str | None = None) -> None:
    """Drop cached document catalogs for one workspace, or all workspaces."""
    if workspace_id is None:
        _document_catalogs.clear()
        return
    _document_catalogs.pop(workspace_id, None)


def get_vector_store(caller: TrustedCallerDep) -> VectorStore:
    """Workspace-bound vector store for the trusted caller (#448)."""
    return get_vector_store_for(caller.workspace_id)


def get_document_catalog(caller: TrustedCallerDep) -> DocumentCatalog:
    """Workspace-bound document catalog for the trusted caller (#448)."""
    return get_document_catalog_for(caller.workspace_id)


def get_env_vector_store() -> VectorStore:
    """Env-bound vector store for Drive paths still process-bound."""
    settings = get_settings()
    bound = process_bound_workspace_id_from_settings(settings)
    if bound is None:
        raise HTTPException(
            status_code=403,
            detail="Workspace is not available on this service.",
        )
    return get_vector_store_for(bound)


def get_env_document_catalog() -> DocumentCatalog:
    """Env-bound catalog for Drive paths still process-bound."""
    settings = get_settings()
    bound = process_bound_workspace_id_from_settings(settings)
    if bound is None:
        raise HTTPException(
            status_code=403,
            detail="Workspace is not available on this service.",
        )
    return get_document_catalog_for(bound)


@lru_cache(maxsize=1)
def get_prompt_repository() -> PromptRepository:
    """Process-cached prompt repository."""
    return build_prompt_repository(get_settings())


def get_runtime_settings(
    settings: Annotated[Settings, Depends(get_settings)],
) -> GetRuntimeSettings:
    """Build the runtime settings catalog use case for this request."""
    return build_runtime_settings(settings)


def get_probe_ollama_status(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ProbeOllamaStatus:
    """Build the Ollama probe use case for this request."""
    return build_probe_ollama_status(settings)


class AskFactory(Protocol):
    """Build a ``GroundedAsk`` for one request's runtime selection."""

    def __call__(
        self,
        runtime: ChatRuntimeRequest | None,
        *,
        source_locator: SourceLocatorView | None = None,
    ) -> GroundedAsk: ...


@lru_cache(maxsize=1)
def get_short_term_memory_runtime() -> ShortTermMemoryRuntime:
    """Process-cached short-term agent memory runtime (InMemorySaver)."""
    return build_short_term_memory_runtime(get_settings())


@lru_cache(maxsize=1)
def get_clarification_context_store() -> ClarificationContextStore:
    """Process-cached clarification context for multi-turn workflow follow-ups."""
    from composition.chat.clarification_context import InMemoryClarificationContextStore

    return InMemoryClarificationContextStore()


def ignore_client_model_overrides(runtime: ChatRuntimeRequest | None) -> None:
    """Ignore client provider/model/base URL overrides (#464).

    The shipped web client still sends saved Settings preferences. Workspace AI
    profiles own model selection; unrelated runtime options such as
    ``response_style`` and numeric ``settings`` remain applied by callers.
    """
    del runtime


# Backward-compatible alias used by tests that still import the old name.
reject_client_model_overrides = ignore_client_model_overrides


def get_ask_factory(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
    vector_store: Annotated[VectorStore, Depends(get_vector_store)],
    prompt_repository: Annotated[PromptRepository, Depends(get_prompt_repository)],
    short_term_memory: Annotated[
        ShortTermMemoryRuntime, Depends(get_short_term_memory_runtime)
    ],
    clarification_context_store: Annotated[
        ClarificationContextStore, Depends(get_clarification_context_store)
    ],
) -> AskFactory:
    """Return a factory that builds ask from the trusted workspace AI profile."""

    from application.cross_workspace.retrieve import CrossWorkspaceRewriteAndRetrieve
    from composition.auth import build_project_access_policy
    from composition.container import (
        build_retrieve_knowledge,
        build_rewrite_and_retrieve_knowledge,
    )
    from composition.providers.runtime import build_workspace_ai_runtime

    def factory(
        runtime: ChatRuntimeRequest | None,
        *,
        source_locator: SourceLocatorView | None = None,
    ) -> GroundedAsk:
        ignore_client_model_overrides(runtime)
        # Fresh runtime per ask so profile/credential changes apply within a
        # long-lived worker without relying on process restart (#464).
        ai_runtime = build_workspace_ai_runtime(
            settings, workspace_id=caller.workspace_id
        )
        chat_model = ai_runtime.chat_model()
        resolved = ai_runtime.resolved("chat")
        # Active-workspace rewrite stack supplies the shared rewriter for
        # cross-workspace fan-out (#497): rewrite once, then retrieve per ws.
        rewrite = build_rewrite_and_retrieve_knowledge(
            settings,
            vector_store=vector_store,
            workspace_id=caller.workspace_id,
            ai_runtime=ai_runtime,
        )
        from composition.auth.authorization import is_active_system_admin

        auth_store = build_auth_store(settings)
        cross_workspace = CrossWorkspaceRewriteAndRetrieve(
            rewrite.query_rewriter,
            memberships=auth_store,
            principal=caller.principal,
            policy_for_workspace=lambda ws: build_project_access_policy(
                settings, workspace_id=ws
            ),
            retrieve_for_workspace=lambda ws: build_retrieve_knowledge(
                settings,
                vector_store=get_vector_store_for(ws),
                workspace_id=ws,
            ),
            hybrid_alpha=settings.retrieval.hybrid_alpha,
            hybrid_enabled=settings.retrieval.hybrid_enabled,
            max_input_length=settings.max_input_length,
            membership_independent=is_active_system_admin(
                auth_store, caller.principal.user_id
            ),
            active_workspace_ids=lambda: tuple(
                row.workspace_id
                for row in auth_store.list_workspaces()
                if row.lifecycle == "active"
            ),
        )
        return build_tool_augmented_ask(
            settings,
            chat_model=chat_model,
            vector_store=vector_store,
            prompt_repository=prompt_repository,
            provider=resolved.provider,
            model=resolved.model_id,
            base_url=resolved.base_url,
            short_term_memory=short_term_memory,
            client_source_locator=source_locator,
            clarification_context_store=clarification_context_store,
            workspace_id=caller.workspace_id,
            ai_runtime=ai_runtime,
            cross_workspace=cross_workspace,
        )

    return factory


def get_clear_agent_thread(
    _caller: TrustedCallerDep,
    short_term_memory: Annotated[
        ShortTermMemoryRuntime, Depends(get_short_term_memory_runtime)
    ],
) -> ClearAgentThread:
    """Clear use case bound to the process short-term memory runtime."""
    return short_term_memory.clear_use_case()


class ListDocumentChunks(Protocol):
    """List stored chunks for one catalogued source reference."""

    def __call__(
        self,
        reference: SourceReference,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> ChunkPage: ...


@dataclass(frozen=True, slots=True)
class DocumentOperations:
    """The composition document seam, bound to this process's settings."""

    list: Callable[[], tuple[CatalogDocument, ...]]
    list_chunks: ListDocumentChunks
    create: Callable[[UploadPayload, OnDuplicate], CreateResult]
    update_document_version: Callable[
        [SourceReference, UploadPayload], CatalogDocument
    ]
    delete: Callable[[SourceReference], None]
    get_content: Callable[[str], tuple[CatalogDocument, UploadPayload]]
    supported_suffixes: frozenset[str]
    max_upload_bytes: int


def get_document_operations(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> DocumentOperations:
    """Bind list/create/version-update/delete to the trusted caller workspace (#448).

    The store is not built here — catalog ``list`` must work without embedding
    credentials. Mutating operations and ``list_chunks`` resolve the
    workspace-keyed vector/catalog cache on first use.
    """
    workspace_id = caller.workspace_id

    def create(
        payload: UploadPayload,
        on_duplicate: OnDuplicate = "reject",
    ) -> CreateResult:
        return create_uploaded_document(
            settings,
            payload,
            on_duplicate=on_duplicate,
            catalog=get_document_catalog_for(workspace_id),
            vector_store=get_vector_store_for(workspace_id),
            workspace_id=workspace_id,
        )

    def update_version(
        reference: SourceReference, payload: UploadPayload
    ) -> CatalogDocument:
        return update_document_version(
            settings,
            reference,
            payload,
            catalog=get_document_catalog_for(workspace_id),
            vector_store=get_vector_store_for(workspace_id),
            workspace_id=workspace_id,
        )

    def delete(reference: SourceReference) -> None:
        delete_uploaded_document(
            settings,
            reference,
            catalog=get_document_catalog_for(workspace_id),
            vector_store=get_vector_store_for(workspace_id),
            workspace_id=workspace_id,
        )

    def content(source_id: str) -> tuple[CatalogDocument, UploadPayload]:
        return get_uploaded_document_content(
            settings,
            source_id,
            catalog=get_document_catalog_for(workspace_id),
            workspace_id=workspace_id,
        )

    def list_chunks(
        reference: SourceReference,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> ChunkPage:
        return list_uploaded_document_chunks(
            settings,
            reference,
            catalog=get_document_catalog_for(workspace_id),
            vector_store=get_vector_store_for(workspace_id),
            workspace_id=workspace_id,
            limit=limit,
            offset=offset,
        )

    return DocumentOperations(
        list=lambda: list_uploaded_documents(
            settings, catalog=get_document_catalog_for(workspace_id)
        ),
        list_chunks=list_chunks,
        create=create,
        update_document_version=update_version,
        delete=delete,
        get_content=content,
        supported_suffixes=SUPPORTED_UPLOAD_SUFFIXES,
        max_upload_bytes=settings.max_upload_bytes,
    )


def get_google_drive_status(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> GoogleDriveStatus:
    """Report Drive configuration presence and extra availability."""
    require_process_bound_workspace(caller, settings)
    return google_drive_status(
        settings, catalog_factory=get_env_document_catalog
    )


def get_github_status(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> GitHubStatus:
    """Report GitHub configuration presence and extra availability."""
    workspace_id = caller.workspace_id
    return github_status(
        settings,
        workspace_id=workspace_id,
        catalog=get_document_catalog_for(workspace_id),
    )


def get_google_drive_sync(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], ConnectorSyncResponse]:
    """Return a Drive sync callable that builds the vector store lazily.

    The store is not built here — unconfigured POST must 409 without embedding
    credentials. After the not-connected / reauth / selection guards,
    ``sync_google_drive_oauth`` reuses the process-cached DualWrite/BM25 store.
    Drive connector paths stay env-bound until a per-workspace grant store ships.
    """
    require_process_bound_workspace(caller, settings)

    def sync() -> ConnectorSyncResponse:
        return sync_google_drive_oauth(
            settings,
            catalog_factory=get_env_document_catalog,
            vector_store_factory=get_env_vector_store,
        )

    return sync


def get_github_sync(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], ConnectorSyncResponse]:
    """Return a GitHub sync callable that builds the vector store lazily."""
    workspace_id = caller.workspace_id

    def sync() -> ConnectorSyncResponse:
        return sync_github_oauth(
            settings,
            workspace_id=workspace_id,
            catalog_factory=lambda: get_document_catalog_for(workspace_id),
            vector_store_factory=lambda: get_vector_store_for(workspace_id),
        )

    return sync


def get_google_drive_oauth_start(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], str]:
    """Return a callable that issues CSRF state and builds Google's auth URL."""
    require_process_bound_workspace(caller, settings)

    def start() -> str:
        url = start_google_drive_oauth(
            settings,
            user_id=caller.principal.user_id,
            workspace_id=caller.workspace_id,
        )
        emit_workspace_audit(
            settings,
            caller,
            action="connector.oauth.start",
            resource_kind="connector",
            resource_id="google_drive",
            outcome="allowed",
            resource_in_trusted_workspace=True,
        )
        return url

    return start


def get_github_oauth_start(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], str]:
    """Return a callable that issues CSRF state and builds GitHub's auth URL."""

    def start() -> str:
        url = start_github_oauth(
            settings,
            user_id=caller.principal.user_id,
            workspace_id=caller.workspace_id,
        )
        emit_workspace_audit(
            settings,
            caller,
            action="connector.oauth.start",
            resource_kind="connector",
            resource_id="github",
            outcome="allowed",
            resource_in_trusted_workspace=True,
        )
        return url

    return start


def get_google_drive_oauth_callback(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[str | None, str | None, str | None], str]:
    """Return a callable that completes the OAuth callback."""
    require_process_bound_workspace(caller, settings)

    def complete(
        state: str | None, code: str | None, error: str | None
    ) -> str:
        url = complete_google_drive_oauth(
            settings,
            state=state,
            code=code,
            error=error,
            user_id=caller.principal.user_id,
            workspace_id=caller.workspace_id,
        )
        emit_oauth_callback_audit(
            settings,
            caller,
            connector_id="google_drive",
            hub_param="drive",
            redirect_url=url,
        )
        return url

    return complete


def get_github_oauth_callback(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[str | None, str | None, str | None], str]:
    """Return a callable that completes the GitHub OAuth callback."""

    def complete(
        state: str | None, code: str | None, error: str | None
    ) -> str:
        url = complete_github_oauth(
            settings,
            state=state,
            code=code,
            error=error,
            user_id=caller.principal.user_id,
            workspace_id=caller.workspace_id,
        )
        emit_oauth_callback_audit(
            settings,
            caller,
            connector_id="github",
            hub_param="github",
            redirect_url=url,
        )
        return url

    return complete


def get_google_drive_disconnect(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], None]:
    """Return a callable that revokes and deletes the stored user grant."""
    require_process_bound_workspace(caller, settings)

    def disconnect() -> None:
        disconnect_google_drive_oauth(settings)
        emit_workspace_audit(
            settings,
            caller,
            action="connector.disconnect",
            resource_kind="connector",
            resource_id="google_drive",
            outcome="allowed",
            resource_in_trusted_workspace=True,
        )

    return disconnect


def get_github_disconnect(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], None]:
    """Return a callable that revokes and deletes the stored GitHub grant."""
    workspace_id = caller.workspace_id

    def disconnect() -> None:
        disconnect_github_oauth(
            settings,
            workspace_id=workspace_id,
            catalog_factory=lambda: get_document_catalog_for(workspace_id),
            vector_store_factory=lambda: get_vector_store_for(workspace_id),
        )
        emit_workspace_audit(
            settings,
            caller,
            action="connector.disconnect",
            resource_kind="connector",
            resource_id="github",
            outcome="allowed",
            resource_in_trusted_workspace=True,
        )

    return disconnect


def get_google_drive_browse(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[..., GoogleDriveBrowsePage]:
    """Return a Drive picker listing callable bound to this process."""
    require_process_bound_workspace(caller, settings)

    def browse(
        *,
        parent_id: str | None = None,
        kind: str = "folders",
        query: str | None = None,
        page_token: str | None = None,
    ) -> GoogleDriveBrowsePage:
        return browse_google_drive_items(
            settings,
            parent_id=parent_id,
            kind=kind,
            query=query,
            page_token=page_token,
        )

    return browse


def get_google_drive_create_folder(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[..., GoogleDriveBrowseItem]:
    """Return a Drive folder-create callable bound to this process."""
    require_process_bound_workspace(caller, settings)

    def create(
        *,
        name: str,
        parent_id: str | None = None,
    ) -> GoogleDriveBrowseItem:
        return create_google_drive_folder(
            settings,
            name=name,
            parent_id=parent_id,
        )

    return create


def get_google_drive_selection_read(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], GoogleDriveSelection]:
    """Return a callable that loads the saved Drive selection."""
    require_process_bound_workspace(caller, settings)

    def load() -> GoogleDriveSelection:
        return get_google_drive_selection(settings)

    return load


def get_google_drive_selection_write(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[..., GoogleDriveSelection]:
    """Return a callable that validates and replaces the saved Drive selection."""
    require_process_bound_workspace(caller, settings)

    def save(
        *,
        folders: tuple[GoogleDriveSelectedItem, ...],
        files: tuple[GoogleDriveSelectedItem, ...],
    ) -> GoogleDriveSelection:
        return put_google_drive_selection(
            settings, folders=folders, files=files
        )

    return save


def get_github_repo_list(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[..., GitHubRepoPage]:
    """Return a GitHub repository listing callable for the Hub picker."""

    def list_repos(*, page: int = 1) -> GitHubRepoPage:
        return list_github_repositories(
            settings,
            workspace_id=caller.workspace_id,
            page=page,
        )

    return list_repos


def get_github_project_list(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[..., GitHubProjectPage]:
    """Return a GitHub ProjectV2 listing callable for the Hub picker."""

    def list_projects(
        *,
        owner_login: str,
        after: str | None = None,
    ) -> GitHubProjectPage:
        return list_github_projects(
            settings,
            workspace_id=caller.workspace_id,
            owner_login=owner_login,
            after=after,
        )

    return list_projects


def get_github_selection_read(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], GitHubSelection]:
    """Return a callable that loads the saved GitHub selection."""

    def load() -> GitHubSelection:
        return get_github_selection(
            settings, workspace_id=caller.workspace_id
        )

    return load


def get_github_selection_write(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[..., GitHubSelection]:
    """Return a callable that validates and replaces the saved GitHub selection."""

    def save(
        *,
        owner: str | None = None,
        repo: str | None = None,
        project_owner: str | None = None,
        project_number: int | None = None,
        repositories=None,
    ) -> GitHubSelection:
        from composition.github.models import GitHubRepoTarget

        targets = None
        if repositories is not None:
            targets = tuple(
                GitHubRepoTarget(
                    owner=item.owner,
                    repo=item.repo,
                    ref=getattr(item, "ref", None),
                    include_prefixes=tuple(
                        getattr(item, "include_prefixes", ()) or ()
                    ),
                    exclude_prefixes=tuple(
                        getattr(item, "exclude_prefixes", ()) or ()
                    ),
                    extensions=(
                        None
                        if getattr(item, "extensions", None) is None
                        else tuple(item.extensions)
                    ),
                    filename_globs=(
                        None
                        if getattr(item, "filename_globs", None) is None
                        else tuple(item.filename_globs)
                    ),
                )
                for item in repositories
            )
        workspace_id = caller.workspace_id
        return put_github_selection(
            settings,
            workspace_id=workspace_id,
            owner=owner,
            repo=repo,
            project_owner=project_owner,
            project_number=project_number,
            repositories=targets,
            catalog_factory=lambda: get_document_catalog_for(workspace_id),
            vector_store_factory=lambda: get_vector_store_for(workspace_id),
        )

    return save


def _role_assignments_for(settings: Settings, caller: ProjectAccessCaller):
    from composition.auth.authorization import load_role_assignments

    return load_role_assignments(
        build_auth_store(settings), caller.principal.user_id
    )


def _require_safe_jira_status_read(
    settings: Settings, caller: ProjectAccessCaller
) -> None:
    from composition.auth.authorization import build_authorization_policy
    from composition.auth.connector_permission import may_read_safe_workspace_jira_status

    if may_read_safe_workspace_jira_status(
        authz_policy=build_authorization_policy(),
        assignments=_role_assignments_for(settings, caller),
        workspace_id=caller.workspace_id,
    ):
        return
    emit_workspace_audit(
        settings,
        caller,
        action="authz.deny",
        resource_kind="connector",
        resource_id="jira",
        outcome="denied",
        resource_in_trusted_workspace=True,
    )
    raise HTTPException(status_code=403, detail="Forbidden.")


def _require_workspace_connectors_manage(
    settings: Settings, caller: ProjectAccessCaller
) -> None:
    from composition.auth.authorization import build_authorization_policy
    from composition.auth.connector_permission import may_manage_workspace_connectors

    if may_manage_workspace_connectors(
        authz_policy=build_authorization_policy(),
        assignments=_role_assignments_for(settings, caller),
        workspace_id=caller.workspace_id,
    ):
        return
    emit_workspace_audit(
        settings,
        caller,
        action="authz.deny",
        resource_kind="connector",
        resource_id="jira",
        outcome="denied",
        resource_in_trusted_workspace=True,
    )
    raise HTTPException(status_code=403, detail="Forbidden.")


class _HubJiraConnectionProbe:
    """Read-only Cloud grant / DC credential presence for disconnect-required."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def has_cloud_grant(self, workspace_id: str) -> bool:
        from composition.jira.cloud import _bound_jira_grant_store

        return (
            _bound_jira_grant_store(
                self._settings, workspace_id=workspace_id
            ).load()
            is not None
        )

    def has_dc_credential(self, workspace_id: str) -> bool:
        from composition.jira.data_center_hub import hub_credential_present

        # Fail closed: catalog/SQLite errors propagate so edition/URL changes
        # are not unlocked when presence cannot be verified (#571 review).
        # Presence reads no ciphertext, so a deployment without the optional
        # vault key can still select an edition.
        return hub_credential_present(self._settings, workspace_id)


def get_jira_status(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> JiraStatus:
    """Report the Jira connection without calling Atlassian."""
    _require_safe_jira_status_read(settings, caller)
    workspace_id = caller.workspace_id
    return jira_status(
        settings,
        workspace_id=workspace_id,
        catalog=get_document_catalog_for(workspace_id),
    )


def get_jira_configuration_get(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], object]:
    """Return a callable that loads safe Hub Jira configuration for the workspace."""
    from application.jira.workspace_config import GetWorkspaceJiraConfig
    from composition.auth.authorization import build_authorization_policy
    from composition.auth.connector_permission import may_manage_workspace_connectors
    from composition.jira.edition import _default_config_store

    _require_safe_jira_status_read(settings, caller)
    workspace_id = caller.workspace_id
    include_sensitive = may_manage_workspace_connectors(
        authz_policy=build_authorization_policy(),
        assignments=_role_assignments_for(settings, caller),
        workspace_id=workspace_id,
    )
    use_case = GetWorkspaceJiraConfig(
        config_store=_default_config_store(settings)
    )

    def load():
        return use_case.execute(
            workspace_id, include_sensitive=include_sensitive
        )

    return load


def get_jira_configuration_put(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[..., object]:
    """Return a callable that CAS-writes Hub Jira configuration (manage required)."""
    from application.jira.workspace_config import (
        PutWorkspaceJiraConfig,
        PutWorkspaceJiraConfigRequest,
    )
    from composition.jira.edition import _default_config_store

    _require_workspace_connectors_manage(settings, caller)
    workspace_id = caller.workspace_id
    use_case = PutWorkspaceJiraConfig(
        config_store=_default_config_store(settings),
        connection_probe=_HubJiraConnectionProbe(settings),
    )

    def save(
        *,
        edition: str,
        base_url: str | None,
        expected_version: int,
    ):
        from domain.jira.workspace_config import JiraEdition

        if edition not in ("cloud", "data_center"):
            raise HTTPException(status_code=422, detail="Invalid Jira edition.")
        typed_edition: JiraEdition = edition  # type: ignore[assignment]
        view = use_case.execute(
            PutWorkspaceJiraConfigRequest(
                workspace_id=workspace_id,
                edition=typed_edition,
                base_url=base_url,
                expected_version=expected_version,
            ),
            include_sensitive=True,
        )
        emit_workspace_audit(
            settings,
            caller,
            action="connector.configuration.put",
            resource_kind="connector",
            resource_id="jira",
            outcome="allowed",
            resource_in_trusted_workspace=True,
        )
        return view

    return save


def get_jira_sync(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], ConnectorSyncResponse]:
    """Return a Jira sync callable that builds the vector store lazily."""
    _require_workspace_connectors_manage(settings, caller)
    workspace_id = caller.workspace_id

    def sync() -> ConnectorSyncResponse:
        return sync_jira_oauth(
            settings,
            workspace_id=workspace_id,
            catalog_factory=lambda: get_document_catalog_for(workspace_id),
            vector_store_factory=lambda: get_vector_store_for(workspace_id),
        )

    return sync


def get_jira_oauth_start(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], str]:
    """Return a callable that issues CSRF state and builds the provider auth URL."""
    _require_workspace_connectors_manage(settings, caller)

    def start() -> str:
        url = start_jira_oauth(
            settings,
            user_id=caller.principal.user_id,
            workspace_id=caller.workspace_id,
        )
        emit_workspace_audit(
            settings,
            caller,
            action="connector.oauth.start",
            resource_kind="connector",
            resource_id="jira",
            outcome="allowed",
            resource_in_trusted_workspace=True,
        )
        return url

    return start


def get_jira_oauth_callback(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[str | None, str | None, str | None], str]:
    """Return a callable that completes the OAuth callback (Cloud or DC Hub)."""
    workspace_id = caller.workspace_id

    def complete(state: str | None, code: str | None, error: str | None) -> str:
        url = complete_jira_oauth(
            settings,
            state=state,
            code=code,
            error=error,
            user_id=caller.principal.user_id,
            workspace_id=workspace_id,
            catalog_factory=lambda: get_document_catalog_for(workspace_id),
            vector_store_factory=lambda: get_vector_store_for(workspace_id),
        )
        emit_oauth_callback_audit(
            settings,
            caller,
            connector_id="jira",
            hub_param="jira",
            redirect_url=url,
        )
        return url

    return complete


def get_jira_pat_submit(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[str], JiraStatus]:
    """Return a callable that accepts a write-only Data Center Hub PAT."""
    from application.errors import JiraDataCenterModeError
    from composition.jira.data_center_hub import submit_hub_pat

    _require_workspace_connectors_manage(settings, caller)
    workspace_id = caller.workspace_id

    def submit(pat: str) -> JiraStatus:
        from composition.jira.edition import require_workspace_jira_edition

        edition = require_workspace_jira_edition(
            settings, workspace_id=workspace_id
        )
        if edition != "data_center":
            raise JiraDataCenterModeError(
                "Personal Access Token connect is only available for Jira Data Center."
            )
        # Workspace edition alone gates PAT; env JIRA_DC_* is not required (#567).
        submit_hub_pat(
            settings,
            workspace_id=workspace_id,
            pat=pat,
            catalog_factory=lambda: get_document_catalog_for(workspace_id),
            vector_store_factory=lambda: get_vector_store_for(workspace_id),
        )
        emit_workspace_audit(
            settings,
            caller,
            action="connector.pat.submit",
            resource_kind="connector",
            resource_id="jira",
            outcome="allowed",
            resource_in_trusted_workspace=True,
        )
        return jira_status(
            settings,
            workspace_id=workspace_id,
            catalog=get_document_catalog_for(workspace_id),
        )

    return submit


def get_jira_disconnect(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], None]:
    """Return a callable that deletes the grant and purges Jira documents."""
    _require_workspace_connectors_manage(settings, caller)
    workspace_id = caller.workspace_id

    def disconnect() -> None:
        disconnect_jira_oauth(
            settings,
            workspace_id=workspace_id,
            catalog_factory=lambda: get_document_catalog_for(workspace_id),
            vector_store_factory=lambda: get_vector_store_for(workspace_id),
        )
        emit_workspace_audit(
            settings,
            caller,
            action="connector.disconnect",
            resource_kind="connector",
            resource_id="jira",
            outcome="allowed",
            resource_in_trusted_workspace=True,
        )

    return disconnect


def get_jira_site_list(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], tuple[JiraSiteItem, ...]]:
    """Return a callable listing Jira sites the grant can read (Cloud only)."""
    # Sites remain Cloud-only; reject in DC without process-bound workspace gate.

    def list_sites() -> tuple[JiraSiteItem, ...]:
        return list_jira_sites(settings, workspace_id=caller.workspace_id)

    return list_sites


def get_jira_site_write(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[..., JiraSelection]:
    """Return a callable that selects a Jira site (Cloud only; DC rejects)."""
    _require_workspace_connectors_manage(settings, caller)
    workspace_id = caller.workspace_id

    def save(*, cloud_id: str) -> JiraSelection:
        selection = put_jira_site(
            settings,
            workspace_id=workspace_id,
            cloud_id=cloud_id,
            catalog_factory=lambda: get_document_catalog_for(workspace_id),
            vector_store_factory=lambda: get_vector_store_for(workspace_id),
        )
        emit_workspace_audit(
            settings,
            caller,
            action="connector.site.select",
            resource_kind="connector",
            resource_id="jira",
            outcome="allowed",
            resource_in_trusted_workspace=True,
        )
        return selection

    return save


def get_jira_project_list(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[..., JiraProjectPage]:
    """Return a Jira project listing callable for the Hub picker."""

    def list_projects(*, start_at: int = 0) -> JiraProjectPage:
        return list_jira_projects(
            settings, workspace_id=caller.workspace_id, start_at=start_at
        )

    return list_projects


def get_jira_selection_read(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[[], JiraSelection]:
    """Return a callable that loads the saved Jira selection."""

    def load() -> JiraSelection:
        return get_jira_selection(settings, workspace_id=caller.workspace_id)

    return load


def get_jira_selection_write(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> Callable[..., JiraSelection]:
    """Return a callable that validates and replaces the Jira project selection."""
    _require_workspace_connectors_manage(settings, caller)
    workspace_id = caller.workspace_id

    def save(*, project_keys: list[str]) -> JiraSelection:
        selection = put_jira_selection(
            settings,
            workspace_id=workspace_id,
            project_keys=project_keys,
            catalog_factory=lambda: get_document_catalog_for(workspace_id),
            vector_store_factory=lambda: get_vector_store_for(workspace_id),
        )
        emit_workspace_audit(
            settings,
            caller,
            action="connector.project.select",
            resource_kind="connector",
            resource_id="jira",
            outcome="allowed",
            resource_in_trusted_workspace=True,
        )
        return selection

    return save


SettingsDep = Annotated[Settings, Depends(get_settings)]
RuntimeSettingsDep = Annotated[GetRuntimeSettings, Depends(get_runtime_settings)]
ProbeOllamaStatusDep = Annotated[ProbeOllamaStatus, Depends(get_probe_ollama_status)]
AskFactoryDep = Annotated[AskFactory, Depends(get_ask_factory)]
ClearAgentThreadDep = Annotated[ClearAgentThread, Depends(get_clear_agent_thread)]
ShortTermMemoryRuntimeDep = Annotated[
    ShortTermMemoryRuntime, Depends(get_short_term_memory_runtime)
]
DocumentOperationsDep = Annotated[
    DocumentOperations, Depends(get_document_operations)
]
GoogleDriveStatusDep = Annotated[
    GoogleDriveStatus, Depends(get_google_drive_status)
]
GitHubStatusDep = Annotated[GitHubStatus, Depends(get_github_status)]
GoogleDriveSyncDep = Annotated[
    Callable[[], ConnectorSyncResponse], Depends(get_google_drive_sync)
]
GitHubSyncDep = Annotated[
    Callable[[], ConnectorSyncResponse], Depends(get_github_sync)
]
GoogleDriveOAuthStartDep = Annotated[
    Callable[[], str], Depends(get_google_drive_oauth_start)
]
GitHubOAuthStartDep = Annotated[
    Callable[[], str], Depends(get_github_oauth_start)
]
GoogleDriveOAuthCallbackDep = Annotated[
    Callable[[str | None, str | None, str | None], str],
    Depends(get_google_drive_oauth_callback),
]
GitHubOAuthCallbackDep = Annotated[
    Callable[[str | None, str | None, str | None], str],
    Depends(get_github_oauth_callback),
]
GoogleDriveDisconnectDep = Annotated[
    Callable[[], None], Depends(get_google_drive_disconnect)
]
GitHubDisconnectDep = Annotated[
    Callable[[], None], Depends(get_github_disconnect)
]
GoogleDriveBrowseDep = Annotated[
    Callable[..., GoogleDriveBrowsePage], Depends(get_google_drive_browse)
]
GoogleDriveCreateFolderDep = Annotated[
    Callable[..., GoogleDriveBrowseItem], Depends(get_google_drive_create_folder)
]
GoogleDriveSelectionReadDep = Annotated[
    Callable[[], GoogleDriveSelection], Depends(get_google_drive_selection_read)
]
GoogleDriveSelectionWriteDep = Annotated[
    Callable[..., GoogleDriveSelection], Depends(get_google_drive_selection_write)
]
GitHubRepoListDep = Annotated[
    Callable[..., GitHubRepoPage], Depends(get_github_repo_list)
]
GitHubProjectListDep = Annotated[
    Callable[..., GitHubProjectPage], Depends(get_github_project_list)
]
GitHubSelectionReadDep = Annotated[
    Callable[[], GitHubSelection], Depends(get_github_selection_read)
]
GitHubSelectionWriteDep = Annotated[
    Callable[..., GitHubSelection], Depends(get_github_selection_write)
]
JiraStatusDep = Annotated[JiraStatus, Depends(get_jira_status)]
JiraConfigurationGetDep = Annotated[
    Callable[[], object], Depends(get_jira_configuration_get)
]
JiraConfigurationPutDep = Annotated[
    Callable[..., object], Depends(get_jira_configuration_put)
]
JiraSyncDep = Annotated[Callable[[], ConnectorSyncResponse], Depends(get_jira_sync)]
JiraOAuthStartDep = Annotated[Callable[[], str], Depends(get_jira_oauth_start)]
JiraOAuthCallbackDep = Annotated[
    Callable[[str | None, str | None, str | None], str],
    Depends(get_jira_oauth_callback),
]
JiraPatSubmitDep = Annotated[Callable[[str], JiraStatus], Depends(get_jira_pat_submit)]
JiraDisconnectDep = Annotated[Callable[[], None], Depends(get_jira_disconnect)]
JiraSiteListDep = Annotated[
    Callable[[], tuple[JiraSiteItem, ...]], Depends(get_jira_site_list)
]
JiraSiteWriteDep = Annotated[Callable[..., JiraSelection], Depends(get_jira_site_write)]
JiraProjectListDep = Annotated[
    Callable[..., JiraProjectPage], Depends(get_jira_project_list)
]
JiraSelectionReadDep = Annotated[
    Callable[[], JiraSelection], Depends(get_jira_selection_read)
]
JiraSelectionWriteDep = Annotated[
    Callable[..., JiraSelection], Depends(get_jira_selection_write)
]


def get_test_design_facade(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> TestDesignFacade:
    """Build the test-design facade for this request (pack gated at call time)."""
    from composition.container import build_test_design_facade

    # Trusted request workspace drives Hub Jira edition/credentials (#568).
    return build_test_design_facade(settings, workspace_id=caller.workspace_id)


TestDesignFacadeDep = Annotated[TestDesignFacade, Depends(get_test_design_facade)]


def get_test_design_export_facade(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> TestDesignFacade:
    """Xray export facade for the trusted caller workspace (#569)."""
    return get_test_design_facade(settings, caller)


def get_test_design_drive_export_facade(
    settings: Annotated[Settings, Depends(get_settings)],
    caller: TrustedCallerDep,
) -> TestDesignFacade:
    """Google Drive export stays process-bound until Drive is workspace-scoped."""
    require_process_bound_workspace(caller, settings)
    return get_test_design_facade(settings, caller)


TestDesignExportFacadeDep = Annotated[
    TestDesignFacade, Depends(get_test_design_export_facade)
]
TestDesignDriveExportFacadeDep = Annotated[
    TestDesignFacade, Depends(get_test_design_drive_export_facade)
]


@lru_cache(maxsize=1)
def _submit_response_feedback_cached():
    from composition.container import build_submit_response_feedback

    return build_submit_response_feedback(get_settings())


def get_submit_response_feedback(_caller: TrustedCallerDep):
    """Submit-feedback use case after trusted caller resolution (#447)."""
    _ = _caller
    return _submit_response_feedback_cached()


@lru_cache(maxsize=1)
def _clear_response_feedback_cached():
    from composition.container import build_clear_response_feedback

    return build_clear_response_feedback(get_settings())


def get_clear_response_feedback(_caller: TrustedCallerDep):
    """Clear-feedback use case after trusted caller resolution (#447)."""
    _ = _caller
    return _clear_response_feedback_cached()


@lru_cache(maxsize=1)
def _get_response_feedback_cached():
    from composition.container import build_get_response_feedback

    return build_get_response_feedback(get_settings())


def get_get_response_feedback(_caller: TrustedCallerDep):
    """Get-feedback use case after trusted caller resolution (#447)."""
    _ = _caller
    return _get_response_feedback_cached()


SubmitResponseFeedbackDep = Annotated[
    object, Depends(get_submit_response_feedback)
]
ClearResponseFeedbackDep = Annotated[
    object, Depends(get_clear_response_feedback)
]
GetResponseFeedbackDep = Annotated[
    object, Depends(get_get_response_feedback)
]


_project_use_cases: dict[str, object] = {}
_project_access_policies: dict[str, object] = {}


def _project_use_cases_cached(workspace_id: str | None = None):
    """Clear or return cached project use cases (tests pass None to clear)."""
    if workspace_id is None:
        _project_use_cases.clear()
        return None
    cached = _project_use_cases.get(workspace_id)
    if cached is None:
        from composition.project.container import build_project_use_cases

        cached = build_project_use_cases(
            get_settings(), workspace_id=workspace_id
        )
        _project_use_cases[workspace_id] = cached
    return cached


def get_project_use_cases(caller: TrustedCallerDep):
    """Project use cases bound to the trusted caller workspace (#448)."""
    return _project_use_cases_cached(caller.workspace_id)


ProjectUseCasesDep = Annotated[object, Depends(get_project_use_cases)]


def _project_access_policy_cached(workspace_id: str | None = None):
    """Clear or return cached project access policy (tests pass None to clear)."""
    if workspace_id is None:
        _project_access_policies.clear()
        return None
    cached = _project_access_policies.get(workspace_id)
    if cached is None:
        from composition.auth import build_project_access_policy

        cached = build_project_access_policy(
            get_settings(), workspace_id=workspace_id
        )
        _project_access_policies[workspace_id] = cached
    return cached


def get_project_access_policy(caller: TrustedCallerDep):
    """Membership/grant project isolation policy for trusted workspace (#448).

    ``can_read`` is a project-scope isolation gate, not write/action RBAC (#456).
    """
    return _project_access_policy_cached(caller.workspace_id)


ProjectAccessPolicyDep = Annotated[object, Depends(get_project_access_policy)]


def get_authorization_policy():
    """Shared catalog RBAC policy (#456)."""
    from composition.auth.authorization import build_authorization_policy

    return build_authorization_policy()


def get_role_assignments(caller: TrustedCallerDep):
    """Server-built role assignments for the trusted caller (#456)."""
    from composition.auth.authorization import load_role_assignments

    return load_role_assignments(
        build_auth_store(get_settings()), caller.principal.user_id
    )


AuthorizationPolicyDep = Annotated[object, Depends(get_authorization_policy)]
RoleAssignmentsDep = Annotated[object, Depends(get_role_assignments)]


_contract_revision_use_cases: dict[str, object] = {}


def _contract_revision_use_cases_cached(workspace_id: str | None = None):
    """Clear or return cached revision use cases (tests pass None to clear)."""
    if workspace_id is None:
        _contract_revision_use_cases.clear()
        return None
    cached = _contract_revision_use_cases.get(workspace_id)
    if cached is None:
        from composition.auth.authorization import (
            build_authorization_policy,
            load_role_assignments,
        )
        from composition.contract_change.wiring import (
            build_contract_revision_use_cases,
        )

        settings = get_settings()
        auth_store = build_auth_store(settings)

        def _assignments_for(caller):
            return load_role_assignments(auth_store, caller.principal.user_id)

        cached = build_contract_revision_use_cases(
            settings,
            workspace_id=workspace_id,
            access_policy=_project_access_policy_cached(workspace_id),
            authz_policy=build_authorization_policy(),
            assignments_for=_assignments_for,
        )
        _contract_revision_use_cases[workspace_id] = cached
    return cached


def get_contract_revision_use_cases(caller: TrustedCallerDep):
    """Revision use cases bound to the trusted caller workspace (#737)."""
    return _contract_revision_use_cases_cached(caller.workspace_id)


ContractRevisionUseCasesDep = Annotated[
    object, Depends(get_contract_revision_use_cases)
]


_list_artifact_relationships: dict[str, object] = {}


def _list_artifact_relationships_cached(workspace_id: str | None = None):
    """Clear or return cached artifact relationships use case by workspace."""
    if workspace_id is None:
        _list_artifact_relationships.clear()
        return None
    from composition.relationship.container import build_list_artifact_relationships

    cached = _list_artifact_relationships.get(workspace_id)
    if cached is None:
        cached = build_list_artifact_relationships(
            get_settings(), workspace_id=workspace_id
        )
        _list_artifact_relationships[workspace_id] = cached
    return cached


_list_artifact_relationships_cached.cache_clear = (  # type: ignore[attr-defined]
    _list_artifact_relationships.clear
)


def get_list_artifact_relationships(caller: TrustedCallerDep):
    """Artifact relationship list after trusted caller resolution (#447)."""
    return _list_artifact_relationships_cached(caller.workspace_id)


ListArtifactRelationshipsDep = Annotated[
    object, Depends(get_list_artifact_relationships)
]


@lru_cache(maxsize=1)
def get_mcp_access_use_cases():
    """Process-cached MCP access-profile use cases (#324)."""
    from composition.mcp_access.container import build_mcp_access_use_cases

    return build_mcp_access_use_cases(get_settings())


McpAccessUseCasesDep = Annotated[object, Depends(get_mcp_access_use_cases)]
