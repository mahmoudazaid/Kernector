"""Composition root: the only place that constructs infrastructure."""

import logging
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from application.ask_knowledge import AskKnowledge
from application.chunking import CHUNKER_VERSION
from application.ask_service import AskService
from application.errors import (
    ConfigurationError,
    MissingProviderCredentialsError,
    OllamaNotConfiguredError,
    SourceNotConnectedError,
    SourceReauthorizationRequiredError,
)
from domain.errors import ToolSourceNotConnectedError, UnknownProviderError
from domain.providers import require_provider_purpose
from application.ingest_knowledge import IngestKnowledge
from application.invoke_tool import InvokeTool
from application.retrieve_knowledge import RetrieveKnowledge
from application.rewrite_and_retrieve import RewriteAndRetrieveKnowledge
from application.runtime_settings import (
    GetRuntimeSettings,
    ProbeOllamaStatus,
    RuntimeConstraints,
    RuntimeSettingsDefaults,
)
from composition.errors import (
    DocumentOperationError,
    KnowledgeLoadError,
)
from composition.chat.clarification_context import ClarificationContextStore
from composition.chat.correlated_ask import CorrelatedAsk
from composition.logging_config import configure_logging
from composition.chat.recording_chat import RecordingChatModel
from composition.software_delivery.agent import (
    PrepareXrayExport,
    build_agent_orchestrate,
)
from composition.software_delivery.chat import (
    OpaqueInvoke,
    PackSoftwareDeliveryChat,
)
from composition.software_delivery.tools import software_delivery_tools_enabled
from composition.chat.tool_augmented_ask import (
    GroundedAsk,
    ToolAugmentedAsk,
    ToolRunner,
)
from composition.tools.registry import (
    enabled_domain_tool_packs,
    build_tool_registry,
)
from domain.knowledge import (
    ProcessingProfile,
    ScoredChunk,
    SourceDocument,
)
from domain.ports import (
    ChatModel,
    DocumentCatalog,
    EmbeddingModel,
    PromptRepository,
    SourceIdentityStore,
    UploadBlobStore,
    VectorStore,
)
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_catalog import SqlDocumentCatalog
from infrastructure.catalog.sql_source_identities import SqlSourceIdentityStore
from infrastructure.catalog.workspace import WORKSPACE_ID_CONTRACT, parse_workspace_id
from infrastructure.project.sql_store import ProjectStoreError
from infrastructure.config import (
    AnthropicSettings,
    ChromaSettings,
    GeminiSettings,
    OllamaSettings,
    OpenAISettings,
    OpenRouterSettings,
    Settings,
    load_settings,
)
from infrastructure.documents.upload_blob_store import (
    FilesystemUploadBlobStore,
)
from infrastructure.documents.uploaded_files import (
    CONTENT_TYPE_BY_FORMAT,
    SUPPORTED_SUFFIXES,
    unsupported_document_type_detail,
)
from infrastructure.embeddings.gemini import (
    EmbeddingConfigError as GeminiEmbeddingConfigError,
)
from infrastructure.embeddings.gemini import GeminiEmbeddings
from infrastructure.embeddings.openai import (
    EmbeddingConfigError as OpenAIEmbeddingConfigError,
)
from infrastructure.embeddings.openai import OpenAIEmbeddings
from infrastructure.embeddings.openrouter import (
    EmbeddingConfigError,
    OpenRouterEmbeddings,
)
from infrastructure.knowledge.corpus import CorpusLoadError, load_knowledge_corpus
from infrastructure.llm.anthropic import AnthropicChat
from infrastructure.llm.anthropic import ChatConfigError as AnthropicChatConfigError
from infrastructure.llm.chat_query_rewriter import ChatQueryRewriter
from infrastructure.llm.gemini import ChatConfigError as GeminiChatConfigError
from infrastructure.llm.gemini import GeminiChat
from infrastructure.llm.ollama import (
    OllamaBaseUrlMissingError,
    OllamaChat,
    OllamaConfigError,
    OllamaModelMissingError,
)
from infrastructure.llm.ollama import probe_ollama as _probe_ollama
from infrastructure.llm.openai import ChatConfigError as OpenAIChatConfigError
from infrastructure.llm.openai import OpenAIChat
from infrastructure.llm.openrouter import ChatConfigError, OpenRouterChat
from infrastructure.llm.query_rewrite import (
    OpenRouterQueryRewriter,
    QueryRewriteConfigError,
)
from infrastructure.prompts.markdown_repository import MarkdownPromptRepository
from infrastructure.lexical.bm25 import Bm25LexicalIndex
from infrastructure.vectorstore.chroma import ChromaVectorStore
from infrastructure.vectorstore.dual_write import DualWriteVectorStore
from infrastructure.vectorstore.workspace_path import workspace_chroma_persist_path

if TYPE_CHECKING:
    from composition.test_design.facade import TestDesignFacade

SUPPORTED_UPLOAD_SUFFIXES: frozenset[str] = SUPPORTED_SUFFIXES

# Re-export so presentation adapters share one unsupported-type sentence.
unsupported_upload_type_detail = unsupported_document_type_detail
# Same single source for preview/download Content-Type as upload suffixes.
UPLOAD_CONTENT_TYPE_BY_FORMAT: dict[str, str] = CONTENT_TYPE_BY_FORMAT

logger = logging.getLogger(__name__)


def _build_openrouter(
    settings: Settings, model: str | None, base_url: str | None
) -> ChatModel:
    del base_url  # OpenRouter ignores per-request base URL overrides.
    config = _openrouter_runtime_config(settings, model=model)
    try:
        return OpenRouterChat(config)
    except ChatConfigError as exc:
        raise MissingProviderCredentialsError(str(exc)) from exc


def _build_ollama(
    settings: Settings, model: str | None, base_url: str | None
) -> ChatModel:
    config = _ollama_runtime_config(settings, model=model, base_url=base_url)
    try:
        return OllamaChat(config)
    except OllamaBaseUrlMissingError as exc:
        raise OllamaNotConfiguredError(str(exc)) from exc
    except OllamaModelMissingError as exc:
        raise MissingProviderCredentialsError(str(exc)) from exc
    except OllamaConfigError as exc:
        # Future/unclassified Ollama construction failures: treat as credentials.
        raise MissingProviderCredentialsError(str(exc)) from exc


def _build_openai(
    settings: Settings, model: str | None, base_url: str | None
) -> ChatModel:
    del base_url
    config = _openai_runtime_config(settings, model=model)
    try:
        return OpenAIChat(config)
    except OpenAIChatConfigError as exc:
        raise MissingProviderCredentialsError(str(exc)) from exc


def _build_anthropic(
    settings: Settings, model: str | None, base_url: str | None
) -> ChatModel:
    del base_url
    config = _anthropic_runtime_config(settings, model=model)
    try:
        return AnthropicChat(config)
    except AnthropicChatConfigError as exc:
        raise MissingProviderCredentialsError(str(exc)) from exc


def _build_gemini(
    settings: Settings, model: str | None, base_url: str | None
) -> ChatModel:
    del base_url
    config = _gemini_runtime_config(settings, model=model)
    try:
        return GeminiChat(config)
    except GeminiChatConfigError as exc:
        raise MissingProviderCredentialsError(str(exc)) from exc


def _openrouter_runtime_config(
    settings: Settings, *, model: str | None
) -> OpenRouterSettings:
    config = settings.openrouter
    if model:
        config = replace(config, model=model)
    return config


def _ollama_runtime_config(
    settings: Settings, *, model: str | None, base_url: str | None
) -> OllamaSettings:
    config = settings.ollama
    if model:
        config = replace(config, model=model)
    if base_url:
        config = replace(config, base_url=base_url)
    return config


def _openai_runtime_config(
    settings: Settings, *, model: str | None
) -> OpenAISettings:
    config = settings.openai
    if model:
        config = replace(config, model=model)
    return config


def _anthropic_runtime_config(
    settings: Settings, *, model: str | None
) -> AnthropicSettings:
    config = settings.anthropic
    if model:
        config = replace(config, model=model)
    return config


def _gemini_runtime_config(
    settings: Settings, *, model: str | None
) -> GeminiSettings:
    config = settings.gemini
    if model:
        config = replace(config, model=model)
    return config


_CHAT_MODELS: Mapping[str, Callable[[Settings, str | None, str | None], ChatModel]] = {
    "openrouter": _build_openrouter,
    "openai": _build_openai,
    "anthropic": _build_anthropic,
    "gemini": _build_gemini,
    "ollama": _build_ollama,
}


def available_providers() -> tuple[str, ...]:
    """Chat-buildable provider keys (not purpose-aware discovery).

    Purpose-aware callers should use ``known_providers()`` + ``supports``.
    Env credentials remain transitional bootstrap (#462→#466).
    """
    return tuple(_CHAT_MODELS)


# Settings UI / preferences / ChatRuntimeRequest still accept only these (#462).
_RUNTIME_CATALOG_PROVIDERS = frozenset({"openrouter", "ollama"})


def build_runtime_settings(settings: Settings) -> GetRuntimeSettings:
    """Wire :class:`GetRuntimeSettings` from env Settings + available providers.

    Catalog providers stay limited to what the Settings UI and preference
    schema accept until native-provider UI work lands.

    Precedence for safe allowlist defaults (#465): System SQL configuration →
    environment bootstrap. ``GetRuntimeSettings`` remains pure.
    """
    from composition.providers.system_ai_providers_wiring import (
        try_overlay_defaults_from_providers,
    )

    catalog_providers = tuple(
        provider
        for provider in available_providers()
        if provider in _RUNTIME_CATALOG_PROVIDERS
    )
    env_defaults = RuntimeSettingsDefaults(
        provider=settings.provider,
        openrouter_models=tuple(settings.openrouter.models),
        openrouter_default_model=settings.openrouter.model,
        ollama_default_base_url=settings.ollama.base_url,
        ollama_default_model=settings.ollama.model,
        enabled_packs=enabled_domain_tool_packs(settings),
        constraints=RuntimeConstraints(
            max_input_length=settings.max_input_length,
            max_upload_bytes=settings.max_upload_bytes,
            supported_upload_suffixes=tuple(sorted(SUPPORTED_UPLOAD_SUFFIXES)),
        ),
    )
    defaults = try_overlay_defaults_from_providers(env_defaults, settings)
    return GetRuntimeSettings(
        providers=catalog_providers,
        defaults=defaults,
    )


def build_probe_ollama_status(settings: Settings) -> ProbeOllamaStatus:
    """Wire :class:`ProbeOllamaStatus` to the infrastructure Ollama probe."""

    def _probe(base_url: str) -> dict:
        return probe_ollama(settings, base_url)

    return ProbeOllamaStatus(probe=_probe)


def load_runtime_settings() -> Settings:
    """Load environment settings for presentation and other composition callers.

    Wraps ``infrastructure.config.load_settings`` so presentation never imports
    infrastructure. Expected parse failures become ``ConfigurationError``.
    Also applies ``LOG_LEVEL`` via :func:`composition.logging_config.configure_logging`.

    Returns:
        Settings: Frozen runtime configuration for composition factories.

    Raises:
        ConfigurationError: If environment values fail known config validation.
    """
    configure_logging()
    try:
        return load_settings()
    except ValueError as error:
        raise ConfigurationError(str(error)) from error


def load_knowledge_documents(settings: Settings) -> tuple[SourceDocument, ...]:
    """Load normalized knowledge documents from the configured corpus path.

    Args:
        settings (Settings): Runtime settings whose knowledge.corpus_path is used.

    Returns:
        tuple[SourceDocument, ...]: Normalized documents for ingestion.

    Raises:
        KnowledgeLoadError: If the corpus file cannot be loaded or validated.
    """
    try:
        return load_knowledge_corpus(settings.knowledge.corpus_path)
    except CorpusLoadError as error:
        raise KnowledgeLoadError(str(error)) from error


def build_chat_model(
    settings: Settings,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
) -> ChatModel:
    """Build a chat model, applying runtime overrides over the loaded settings.

    `base_url` applies to Ollama only; other providers ignore it.
    Env credentials are transitional bootstrap until workspace SQL profiles
    (#463/#464) and migration docs (#466).
    """
    provider = provider or settings.provider
    require_provider_purpose(provider, "chat")
    factory = _CHAT_MODELS.get(provider)
    if factory is None:
        # Registry knows the id but composition has no chat builder yet.
        raise UnknownProviderError("Unknown provider.")
    return factory(settings, model, base_url)


def build_embedding_model(
    settings: Settings,
    provider: str | None = None,
) -> EmbeddingModel:
    """Build an embedding model.

    Selection rule (#462): ``provider`` defaults to ``\"openrouter\"``, never to
    ``settings.provider``, so Ollama chat keeps OpenRouter embeddings. Pass
    ``provider=`` explicitly to activate OpenAI/Gemini embeddings.
    """
    effective = provider if provider is not None else "openrouter"
    require_provider_purpose(effective, "embedding")
    try:
        if effective == "openrouter":
            return OpenRouterEmbeddings(settings.openrouter)
        if effective == "openai":
            return OpenAIEmbeddings(settings.openai)
        if effective == "gemini":
            return GeminiEmbeddings(settings.gemini)
    except (
        EmbeddingConfigError,
        OpenAIEmbeddingConfigError,
        GeminiEmbeddingConfigError,
    ) as exc:
        raise ConfigurationError(str(exc)) from exc
    raise UnknownProviderError("Unknown provider.")


def chroma_settings_for_workspace(
    settings: Settings, workspace_id: str
) -> ChromaSettings:
    """Bind Chroma settings to a case-safe persist directory for *workspace_id*."""
    try:
        persist_path = workspace_chroma_persist_path(
            settings.chroma.persist_path, workspace_id
        )
    except ValueError as error:
        raise ConfigurationError(str(error)) from error
    return ChromaSettings(
        persist_path=persist_path,
        collection=settings.chroma.collection,
    )


def build_chroma_vector_store(
    settings: Settings, *, workspace_id: str | None = None
) -> ChromaVectorStore:
    """Return Chroma only (no BM25 hydrate). For chunk listing and similar reads.

    When *workspace_id* is omitted, binds to ``DOCUMENT_CATALOG_WORKSPACE_ID``.
    """
    bound = (
        workspace_id
        if workspace_id is not None
        else _require_workspace_id(settings)
    )
    return ChromaVectorStore(chroma_settings_for_workspace(settings, bound))


def build_vector_store(
    settings: Settings, *, workspace_id: str | None = None
) -> VectorStore:
    """Build a workspace-bound vector store (DualWrite when hybrid is enabled).

    Pure factory: each call returns a fresh instance. Process caching by
    workspace belongs in presentation deps (#448).
    """
    chroma = build_chroma_vector_store(settings, workspace_id=workspace_id)
    if not settings.retrieval.hybrid_enabled:
        return chroma
    if settings.retrieval.hybrid_alpha == 0.0:
        # Vector-only hybrid endpoint: no BM25 hydrate.
        return chroma
    lexical = Bm25LexicalIndex()
    for page in chroma.iter_lexical_chunk_pages():
        lexical.ingest(page)
    lexical.rebuild()
    return DualWriteVectorStore(chroma, lexical)


def build_processing_profile(
    settings: Settings,
    *,
    workspace_id: str | None = None,
    ai_runtime=None,
) -> ProcessingProfile:
    """Return the chunking and embedding profile fingerprinted on READY rows.

    When *ai_runtime* (or *workspace_id*) is provided, ``embedding_model`` comes
    from the deployment-resolved embedding purpose (#521/#531) and includes
    provider id + model id in the processing fingerprint (#380/#527). Missing
    System AI defaults fail closed; env LLM vars are not consulted at runtime.
    """
    from application.providers.embedding_identity import (
        processing_embedding_model_field,
    )

    if ai_runtime is None and workspace_id is not None:
        from composition.providers.runtime import build_workspace_ai_runtime

        ai_runtime = build_workspace_ai_runtime(settings, workspace_id=workspace_id)
    if ai_runtime is not None:
        embedding_model = processing_embedding_model_field(
            ai_runtime.resolved("embedding")
        )
    else:
        model_id = settings.openrouter.embedding_model.strip()
        if not model_id:
            raise ConfigurationError(
                "Missing OPENROUTER_EMBEDDING_MODEL. Add it to .env before embedding."
            )
        from domain.providers.profiles import ResolvedAiProfile

        embedding_model = processing_embedding_model_field(
            ResolvedAiProfile(
                purpose="embedding",
                provider="openrouter",
                model_id=model_id,
                base_url=settings.openrouter.base_url,
                credential_id=None,
                parameters={},
                source="env",
            )
        )
    return ProcessingProfile(
        chunker_version=CHUNKER_VERSION,
        chunk_size=settings.chunking.chunk_size,
        chunk_overlap=settings.chunking.chunk_overlap,
        embedding_model=embedding_model,
    )


def build_ingest_knowledge(
    settings: Settings,
    *,
    vector_store: VectorStore | None = None,
    workspace_id: str | None = None,
    ai_runtime=None,
) -> IngestKnowledge:
    """Wire the ingest use case from the loaded settings.

    Only the embedding adapter's own configuration failure is mapped to a typed
    `ConfigurationError`. Vector-store failures keep `ChromaStoreError`: a
    missing credential and an unreadable collection are different problems, and
    relabelling the latter would send a caller looking in the wrong place.

    Pure, like `build_vector_store`: a fresh instance per call, so no open
    SQLite handle is retained across callers. A caller that already holds a
    store passes it in rather than opening a second client on the same
    collection.

    Raises:
        ConfigurationError: The embedding credentials are missing or unusable.
    """
    if ai_runtime is None and workspace_id is not None:
        from composition.providers.runtime import build_workspace_ai_runtime

        ai_runtime = build_workspace_ai_runtime(settings, workspace_id=workspace_id)

    try:
        if ai_runtime is not None:
            embedding_model = ai_runtime.embedding_model()
        else:
            embedding_model = build_embedding_model(settings)
    except EmbeddingConfigError as exc:
        raise ConfigurationError(str(exc)) from exc
    if vector_store is None:
        vector_store = build_vector_store(settings, workspace_id=workspace_id)
    profile = build_processing_profile(
        settings, workspace_id=workspace_id, ai_runtime=ai_runtime
    )
    from application.providers.embedding_identity import (
        equivalent_embedding_model_identities,
    )
    from domain.knowledge import fingerprint_embedding_model

    write_profile = fingerprint_embedding_model(profile.embedding_model)
    reuse_profiles = tuple(
        fingerprint_embedding_model(identity)
        for identity in equivalent_embedding_model_identities(profile.embedding_model)
        if fingerprint_embedding_model(identity) != write_profile
    )
    return IngestKnowledge(
        embedding_model,
        vector_store,
        chunk_size=settings.chunking.chunk_size,
        chunk_overlap=settings.chunking.chunk_overlap,
        embedding_profile=write_profile,
        reuse_embedding_profiles=reuse_profiles,
    )


def build_retrieve_knowledge(
    settings: Settings,
    *,
    vector_store: VectorStore | None = None,
    workspace_id: str | None = None,
    ai_runtime=None,
    document_catalog: DocumentCatalog | None = None,
    reindex_guard: bool = True,
) -> RetrieveKnowledge:
    """Wire the retrieve use case from the loaded settings.

    Only the embedding adapter's own configuration failure is mapped to a typed
    `ConfigurationError`. Vector-store failures keep `ChromaStoreError`.

    Pure, like `build_ingest_knowledge`: a fresh instance per call. A caller
    that already holds a store passes it in rather than opening a second client
    on the same collection.

    When hybrid alpha is ``1``, no embedding adapter is constructed. When hybrid
    alpha is ``0``, BM25 is not required on the retrieve path.

    When *workspace_id* / *ai_runtime* is set, READY catalog rows must match the
    current processing fingerprint or ``ReindexRequired`` is raised at retrieve
    execute time (#464) — not while assembling chat / ask stacks.

    Raises:
        ConfigurationError: The embedding credentials are missing or unusable.
    """
    from application.providers.reindex_guard import require_ready_processing_fingerprint

    if ai_runtime is None and workspace_id is not None:
        from composition.providers.runtime import build_workspace_ai_runtime

        ai_runtime = build_workspace_ai_runtime(settings, workspace_id=workspace_id)

    hybrid = settings.retrieval.hybrid_enabled
    alpha = settings.retrieval.hybrid_alpha
    needs_embedding = (not hybrid) or alpha < 1.0
    needs_lexical = hybrid and alpha > 0.0

    embedding_model = None
    if needs_embedding:
        try:
            if ai_runtime is not None:
                embedding_model = ai_runtime.embedding_model()
            else:
                embedding_model = build_embedding_model(settings)
        except EmbeddingConfigError as exc:
            raise ConfigurationError(str(exc)) from exc

    if vector_store is None:
        vector_store = build_vector_store(settings, workspace_id=workspace_id)

    pre_retrieve = None
    verify_hit_sources = None
    catalog = document_catalog
    if catalog is None and _catalog_workspace_ready(settings):
        try:
            catalog = build_document_catalog(settings, workspace_id=workspace_id)
        except (
            ConfigurationError,
            DocumentOperationError,
            CatalogError,
            OSError,
        ):
            # Same #373 degrade path as artifact wiring: keep retrieve/chat up.
            catalog = None
    if ai_runtime is not None and reindex_guard and catalog is not None:
        profile = build_processing_profile(
            settings, workspace_id=workspace_id, ai_runtime=ai_runtime
        )

        def pre_retrieve() -> None:
            require_ready_processing_fingerprint(catalog, profile)

    if catalog is not None and vector_store is not None:
        from application.sync.vector_store_consistency import require_sources_vector_sync

        def verify_hit_sources(references) -> None:
            require_sources_vector_sync(catalog, vector_store, references)

    lexical_index = None
    if needs_lexical:
        if not isinstance(vector_store, DualWriteVectorStore):
            raise ConfigurationError(
                "hybrid search with hybrid_alpha > 0 requires DualWriteVectorStore "
                "from build_vector_store; got "
                f"{type(vector_store).__name__}"
            )
        lexical_index = vector_store.lexical

    artifact_lookup = None
    project_ids_for = None
    descriptor_for = None
    if _catalog_workspace_ready(settings):
        try:
            from composition.artifact.container import (
                build_artifact_index,
                build_lookup_artifacts,
            )
            from composition.project.container import build_resolve_projects_for_source

            # Resolver may raise DocumentOperationError / ProjectStoreError;
            # index may raise CatalogError / OSError for a bad SQLite path.
            # Pass workspace_id only when set so one-arg test stubs keep working.
            if workspace_id is None:
                resolve_projects = build_resolve_projects_for_source(settings)
                artifact_index = build_artifact_index(settings)
                artifact_lookup = build_lookup_artifacts(settings)
            else:
                resolve_projects = build_resolve_projects_for_source(
                    settings, workspace_id=workspace_id
                )
                artifact_index = build_artifact_index(
                    settings, workspace_id=workspace_id
                )
                artifact_lookup = build_lookup_artifacts(
                    settings, workspace_id=workspace_id
                )
            project_ids_for = resolve_projects.execute
            descriptor_for = artifact_index.get
        except (
            ConfigurationError,
            DocumentOperationError,
            CatalogError,
            ProjectStoreError,
            OSError,
        ):
            # Unusable catalog / retired-env race: keep retrieve/chat available.
            artifact_lookup = None
            project_ids_for = None
            descriptor_for = None

    return RetrieveKnowledge(
        embedding_model,
        vector_store if needs_embedding else None,
        max_input_length=settings.max_input_length,
        hybrid_enabled=hybrid,
        lexical_index=lexical_index,
        hybrid_alpha=alpha,
        vector_score_floor=(
            settings.retrieval.relevance_threshold if hybrid and alpha < 1.0 else None
        ),
        artifact_lookup=artifact_lookup,
        project_ids_for=project_ids_for,
        descriptor_for=descriptor_for,
        pre_retrieve=pre_retrieve,
        verify_hit_sources=verify_hit_sources,
    )


def build_rewrite_and_retrieve_knowledge(
    settings: Settings,
    *,
    vector_store: VectorStore | None = None,
    workspace_id: str | None = None,
    ai_runtime=None,
    document_catalog: DocumentCatalog | None = None,
    reindex_guard: bool = True,
) -> RewriteAndRetrieveKnowledge:
    """Wire rewrite-then-retrieve from the loaded settings.

    Maps adapter construction failures to ``ConfigurationError``:
    ``QueryRewriteConfigError`` for the rewriter and ``EmbeddingConfigError``
    for the retrieve path. Operational rewrite failures stay
    ``QueryRewriteFailure`` from the use case.

    Pure: a fresh instance per call. Pass an existing ``vector_store`` to share
    one client with ingest or plain retrieve. Set *reindex_guard* False for
    isolated corpora (live eval) that must not consult the production catalog.

    Raises:
        ConfigurationError: Rewrite or embedding credentials are missing.
        UnknownProviderError / UnsupportedProviderPurposeError: Provider unfit.
    """
    if ai_runtime is None and workspace_id is not None:
        from composition.providers.runtime import build_workspace_ai_runtime

        ai_runtime = build_workspace_ai_runtime(settings, workspace_id=workspace_id)
    try:
        if ai_runtime is not None:
            rewriter = _build_query_rewriter_from_runtime(ai_runtime)
        else:
            provider = settings.provider
            require_provider_purpose(provider, "rewrite")
            rewriter = _build_query_rewriter(settings, provider)
    except (
        QueryRewriteConfigError,
        OpenAIChatConfigError,
        AnthropicChatConfigError,
        GeminiChatConfigError,
        ChatConfigError,
    ) as exc:
        raise ConfigurationError(str(exc)) from exc
    retrieve_kwargs: dict[str, object] = {
        "vector_store": vector_store,
        "ai_runtime": ai_runtime,
        "document_catalog": document_catalog,
        "reindex_guard": reindex_guard,
    }
    if workspace_id is not None:
        retrieve_kwargs["workspace_id"] = workspace_id
    retrieve = build_retrieve_knowledge(settings, **retrieve_kwargs)
    return RewriteAndRetrieveKnowledge(
        rewriter,
        retrieve,
        max_input_length=settings.max_input_length,
    )


def _build_query_rewriter_from_runtime(ai_runtime) -> object:
    """Build a QueryRewriter from the resolved rewrite purpose profile."""
    profile = ai_runtime.resolved("rewrite")
    require_provider_purpose(profile.provider, "rewrite")
    secret = ai_runtime._secret_for(profile)
    provider = profile.provider
    if provider == "ollama":
        from langchain_openai import ChatOpenAI
        from pydantic import SecretStr

        base = (profile.base_url or "").rstrip("/")
        if not base or not profile.model_id:
            raise QueryRewriteConfigError(
                "Missing Ollama base URL or model for query rewrite."
            )
        return ChatQueryRewriter(
            ChatOpenAI(
                model=profile.model_id,
                api_key=SecretStr("ollama"),
                base_url=f"{base}/v1",
                timeout=60.0,
            )
        )
    if provider == "openrouter":
        return OpenRouterQueryRewriter(
            OpenRouterSettings(
                api_key=secret,
                base_url=profile.base_url,
                model=profile.model_id,
                models=(profile.model_id,),
                embedding_model="",
                rewrite_model=profile.model_id,
                timeout=60.0,
            )
        )
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        if not secret or not profile.model_id:
            raise OpenAIChatConfigError(
                "Missing OpenAI credentials or model for query rewrite."
            )
        return ChatQueryRewriter(
            ChatOpenAI(
                model=profile.model_id,
                api_key=secret,
                timeout=60.0,
            )
        )
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        if not secret or not profile.model_id:
            raise AnthropicChatConfigError(
                "Missing Anthropic credentials or model for query rewrite."
            )
        return ChatQueryRewriter(
            ChatAnthropic(
                model=profile.model_id,
                api_key=secret,
                timeout=60.0,
            )
        )
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        if not secret or not profile.model_id:
            raise GeminiChatConfigError(
                "Missing Gemini credentials or model for query rewrite."
            )
        return ChatQueryRewriter(
            ChatGoogleGenerativeAI(
                model=profile.model_id,
                google_api_key=secret,
                timeout=60.0,
            )
        )
    raise UnknownProviderError("Unknown provider.")


def _build_query_rewriter(settings: Settings, provider: str):
    """Build a QueryRewriter for ``provider`` (OpenRouter path preserved).

    Ollama chat keeps rewrite on OpenRouter (same as ``build_embedding_model``
    and pre-#462), so per-request Ollama base URL is not required for rewrite.
    """
    if provider in {"openrouter", "ollama"}:
        return OpenRouterQueryRewriter(settings.openrouter)
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        config = settings.openai
        if not config.api_key or not config.model:
            raise OpenAIChatConfigError(
                "Missing OPENAI_API_KEY or OPENAI_MODEL for query rewrite."
            )
        return ChatQueryRewriter(
            ChatOpenAI(
                model=config.model,
                api_key=config.api_key,
                timeout=config.timeout,
            )
        )
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        config = settings.anthropic
        if not config.api_key or not config.model:
            raise AnthropicChatConfigError(
                "Missing ANTHROPIC_API_KEY or ANTHROPIC_MODEL for query rewrite."
            )
        return ChatQueryRewriter(
            ChatAnthropic(
                model=config.model,
                api_key=config.api_key,
                timeout=config.timeout,
            )
        )
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        config = settings.gemini
        if not config.api_key or not config.model:
            raise GeminiChatConfigError(
                "Missing GEMINI_API_KEY or GEMINI_MODEL for query rewrite."
            )
        return ChatQueryRewriter(
            ChatGoogleGenerativeAI(
                model=config.model,
                google_api_key=config.api_key,
                timeout=config.timeout,
            )
        )
    raise UnknownProviderError("Unknown provider.")


def _workspace_store_path(settings: Settings):
    from pathlib import Path

    store_path = Path("data/workspace_store/workspace.sqlite")
    if settings.document_catalog.sql_path is not None:
        store_path = (
            settings.document_catalog.sql_path.parent / "workspace_store.sqlite"
        )
    return store_path


def _response_feedback_path(settings: Settings):
    from pathlib import Path

    store_path = Path("data/feedback/response_feedback.sqlite")
    if settings.document_catalog.sql_path is not None:
        store_path = (
            settings.document_catalog.sql_path.parent / "response_feedback.sqlite"
        )
    return store_path


def build_response_feedback_repository(settings: Settings):
    """Build the workspace-bound SQLite response feedback repository."""
    from infrastructure.feedback.errors import FeedbackStoreError
    from infrastructure.feedback.sql_repository import SqlResponseFeedbackRepository

    workspace_id = _require_workspace_id(settings)
    try:
        return SqlResponseFeedbackRepository(
            _response_feedback_path(settings), workspace_id
        )
    except FeedbackStoreError as error:
        raise ConfigurationError(str(error)) from error
    except OSError as error:
        raise ConfigurationError(
            f"could not open response feedback store: {error}"
        ) from error


def build_submit_response_feedback(settings: Settings):
    """Build the submit-feedback use case for the configured workspace."""
    from application.submit_response_feedback import (
        NullRunProvenanceLookup,
        SubmitResponseFeedback,
    )

    repository = build_response_feedback_repository(settings)
    return SubmitResponseFeedback(
        repository=repository,
        provenance=NullRunProvenanceLookup(),
        workspace_id=_require_workspace_id(settings),
    )


def build_clear_response_feedback(settings: Settings):
    """Build the clear-feedback use case for the configured workspace."""
    from application.submit_response_feedback import ClearResponseFeedback

    return ClearResponseFeedback(
        repository=build_response_feedback_repository(settings)
    )


def build_get_response_feedback(settings: Settings):
    """Build the get-feedback use case for the configured workspace."""
    from application.submit_response_feedback import GetResponseFeedback

    return GetResponseFeedback(
        repository=build_response_feedback_repository(settings)
    )


def _require_workspace_id(settings: Settings) -> str:
    try:
        workspace_id = parse_workspace_id(settings.document_catalog.workspace_id)
    except ValueError as error:
        raise ConfigurationError(
            f"DOCUMENT_CATALOG_WORKSPACE_ID {error}"
        ) from error
    if workspace_id is None:
        raise ConfigurationError(
            f"DOCUMENT_CATALOG_WORKSPACE_ID is required; it {WORKSPACE_ID_CONTRACT}"
        )
    return workspace_id


def _retired_catalog_env_set() -> bool:
    """Return True when a non-blank retired catalog key is still configured."""
    for key in _RETIRED_CATALOG_ENV:
        value = os.getenv(key)
        if value is not None and value.strip():
            return True
    return False


def _catalog_workspace_ready(settings: Settings) -> bool:
    """Return True when artifact / project catalog wiring can be constructed.

    Retrieve and chat must not inherit a catalog-only precondition: when the
    workspace or SQL path is absent or malformed, or a retired catalog env key
    is still set, skip optional artifact lookup instead of raising during
    construction.
    """
    catalog = settings.document_catalog
    if catalog.sql_path is None:
        return False
    if _retired_catalog_env_set():
        return False
    try:
        return parse_workspace_id(catalog.workspace_id) is not None
    except ValueError:
        return False


def _agent_draft_repository(settings: Settings):
    from infrastructure.workspace_store.sql_store import VersionedWorkspaceStore
    from composition.test_design.store import VersionedTestCoverageDraftRepository

    return VersionedTestCoverageDraftRepository(
        VersionedWorkspaceStore(
            _workspace_store_path(settings), _require_workspace_id(settings)
        )
    )


def _agent_export_destination_repository(settings: Settings):
    from infrastructure.workspace_store.sql_store import VersionedWorkspaceStore
    from composition.drive_export.destination_store import (
        VersionedExportDestinationRepository,
    )

    return VersionedExportDestinationRepository(
        VersionedWorkspaceStore(
            _workspace_store_path(settings), _require_workspace_id(settings)
        )
    )


def build_test_design_facade(
    settings: Settings,
    *,
    workspace_id: str,
    connection_store=None,
    oauth_gateway=None,
    client_factory=None,
    jira_config_store=None,
) -> "TestDesignFacade":
    """Wire the test-design HTTP facade (pack gated at call time)."""
    from composition.test_design.facade import TestDesignFacade

    store_path = _workspace_store_path(settings)
    return TestDesignFacade(
        settings=settings,
        store_path=store_path,
        workspace_id=workspace_id,
        jira_config_store=jira_config_store,
        sources=build_test_design_sources(
            settings,
            workspace_id=workspace_id,
            connection_store=connection_store,
            oauth_gateway=oauth_gateway,
            client_factory=client_factory,
            jira_config_store=jira_config_store,
        ),
    )


def build_test_design_sources(
    settings: Settings,
    *,
    workspace_id: str,
    connection_store=None,
    oauth_gateway=None,
    client_factory=None,
    jira_dc_state_store=None,
    jira_dc_client_factory=None,
    jira_dc_settings_provider=None,
    jira_cloud_connection_store=None,
    jira_cloud_gateway=None,
    jira_cloud_client_factory=None,
    jira_config_store=None,
    jira_dc_credential_store=None,
):
    """Register the live sources Test Design may plan from.

    GitHub is always registered. Jira Cloud or Data Center is registered from
    the workspace Hub edition (``resolve_workspace_jira_edition``), not from
    process Data Center env settings. Credentials resolve lazily when a
    reader is requested, so building the registry never requires a grant or a
    network call.
    """
    from composition.jira.edition import (
        resolve_workspace_jira_base_url,
        resolve_workspace_jira_edition,
    )
    from composition.test_design.github_source import build_github_test_design_source
    from composition.test_design.sources import (
        TestDesignSource,
        TestDesignSourceRegistry,
    )

    sources: list[TestDesignSource] = [
        build_github_test_design_source(
            settings,
            connection_store=connection_store,
            oauth_gateway=oauth_gateway,
            client_factory=client_factory,
        )
    ]
    edition = resolve_workspace_jira_edition(
        settings, workspace_id=workspace_id, config_store=jira_config_store
    )
    if edition == "data_center":
        from application.errors import ConfigurationError, JiraInsecureBaseUrlError
        from composition.jira.data_center_hub import bound_hub_credential_store
        from composition.test_design.jira_data_center_source import (
            build_jira_data_center_test_design_source,
        )

        try:
            base_url = resolve_workspace_jira_base_url(
                settings, workspace_id=workspace_id, config_store=jira_config_store
            )
        except JiraInsecureBaseUrlError:
            base_url = None
        if base_url is not None:

            def _hub_credential_store():
                return bound_hub_credential_store(
                    settings,
                    workspace_id=workspace_id,
                    credential_store=jira_dc_credential_store,
                )

            def _hub_dc_project_keys() -> tuple[str, ...]:
                try:
                    view = _hub_credential_store().load()
                except ConfigurationError:
                    return ()
                return () if view is None else tuple(view.project_keys)

            acceptance_field = settings.jira_dc_acceptance_criteria_field
            if jira_dc_settings_provider is not None:
                acceptance_field = jira_dc_settings_provider().acceptance_criteria_field

            sources.append(
                build_jira_data_center_test_design_source(
                    settings=settings,
                    base_url=base_url,
                    credential_store_provider=_hub_credential_store,
                    client_factory=jira_dc_client_factory,
                    project_keys_provider=_hub_dc_project_keys,
                    acceptance_criteria_field=acceptance_field,
                )
            )
    elif edition == "cloud" and _jira_cloud_oauth_ready(settings):
        from application.errors import ConfigurationError, JiraOAuthAppNotConfiguredError
        from composition.test_design.jira_cloud_source import (
            build_jira_cloud_test_design_source,
        )

        try:
            sources.append(
                build_jira_cloud_test_design_source(
                    settings,
                    workspace_id=workspace_id,
                    connection_store=jira_cloud_connection_store,
                    gateway=jira_cloud_gateway,
                    client_factory=jira_cloud_client_factory,
                )
            )
        except (JiraOAuthAppNotConfiguredError, ConfigurationError):
            pass
    return TestDesignSourceRegistry(sources)


def _jira_cloud_oauth_ready(settings: Settings) -> bool:
    from composition.jira.oauth_app import deployment_jira_oauth_ready

    return deployment_jira_oauth_ready(settings, edition="cloud")


def reindex_filter_metadata(
    settings: Settings, *, workspace_id: str | None = None
) -> int:
    """Promote stored ``extra`` keys so metadata filters work on legacy records.

    Opens the workspace-bound Chroma collection directly (not via
    ``build_vector_store``) and rewrites every record's metadata without
    re-embedding. Safe to run repeatedly. Hybrid/BM25 hydration is intentionally
    skipped here; callers that cache DualWrite stores must invalidate that
    workspace cache after reindex so the next build re-hydrates BM25 (#448).

    Returns:
        The number of records rewritten.

    Raises:
        ChromaStoreError: The adapter could not read or rewrite the collection.
    """
    store = build_chroma_vector_store(settings, workspace_id=workspace_id)
    return store.reindex_filter_metadata()


_RETIRED_CATALOG_ENV = (
    "DOCUMENT_CATALOG_BACKEND",
    "DOCUMENT_CATALOG_PATH",
)


def _reject_retired_catalog_env() -> None:
    """Fail when a non-blank retired catalog key is still configured."""
    if _retired_catalog_env_set():
        for key in _RETIRED_CATALOG_ENV:
            value = os.getenv(key)
            if value is not None and value.strip():
                raise ConfigurationError(
                    f"{key} is retired; use DOCUMENT_CATALOG_SQL_PATH and "
                    "DOCUMENT_CATALOG_WORKSPACE_ID"
                )


def build_document_catalog(
    settings: Settings, *, workspace_id: str | None = None
) -> DocumentCatalog:
    """Build the workspace-bound SQL catalog adapter.

    Args:
        settings: Runtime catalog configuration with a ``sql_path``.
        workspace_id: Trusted workspace to bind. When omitted, uses
            ``DOCUMENT_CATALOG_WORKSPACE_ID``.

    Returns:
        DocumentCatalog: ``SqlDocumentCatalog`` bound to one workspace.

    Raises:
        ConfigurationError: ``DOCUMENT_CATALOG_SQL_PATH`` or workspace id is
            absent or invalid, or a retired catalog env key is still set.
        DocumentOperationError: The SQLite file or schema is unusable.
    """
    _reject_retired_catalog_env()
    catalog = settings.document_catalog
    if catalog.sql_path is None:
        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is blank; unset it to use the "
            "data/catalog/catalog.sqlite default"
        )
    if workspace_id is not None:
        try:
            bound = parse_workspace_id(workspace_id)
        except ValueError as error:
            raise ConfigurationError(f"workspace_id {error}") from error
        if bound is None:
            raise ConfigurationError(
                f"workspace_id is required; it {WORKSPACE_ID_CONTRACT}"
            )
    else:
        bound = _require_workspace_id(settings)
    try:
        return SqlDocumentCatalog(catalog.sql_path, bound)
    except CatalogError as error:
        raise DocumentOperationError(str(error)) from error
    except OSError as error:
        raise DocumentOperationError(str(error)) from error


def build_source_identity_store(
    settings: Settings, *, workspace_id: str | None = None
) -> SourceIdentityStore:
    """Build the workspace-bound SQL source identity adapter.

    Uses the same catalog SQLite path as the document catalog. When
    ``workspace_id`` is omitted, binds ``DOCUMENT_CATALOG_WORKSPACE_ID``.
    """
    _reject_retired_catalog_env()
    catalog = settings.document_catalog
    if catalog.sql_path is None:
        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is blank; unset it to use the "
            "data/catalog/catalog.sqlite default"
        )
    if workspace_id is not None:
        try:
            bound = parse_workspace_id(workspace_id)
        except ValueError as error:
            raise ConfigurationError(f"workspace_id {error}") from error
        if bound is None:
            raise ConfigurationError(
                f"workspace_id is required; it {WORKSPACE_ID_CONTRACT}"
            )
    else:
        bound = _require_workspace_id(settings)
    try:
        return SqlSourceIdentityStore(catalog.sql_path, bound)
    except CatalogError as error:
        raise DocumentOperationError(str(error)) from error
    except OSError as error:
        raise DocumentOperationError(str(error)) from error


def build_upload_blob_store(settings: Settings) -> UploadBlobStore:
    """Build durable storage for original uploaded document payloads."""
    return FilesystemUploadBlobStore(settings.upload_blobs.root)


def resolve_catalog(
    settings: Settings,
    *,
    catalog: DocumentCatalog | None,
    catalog_factory: Callable[[], DocumentCatalog] | None,
) -> DocumentCatalog:
    if catalog is not None:
        return catalog
    if catalog_factory is not None:
        return catalog_factory()
    return build_document_catalog(settings)


def lazy_vector_store(
    settings: Settings,
    *,
    vector_store: VectorStore | None = None,
    vector_store_factory: Callable[[], VectorStore] | None = None,
) -> Callable[[], VectorStore]:
    """Memoize one store: ``vector_store`` wins; else factory; else build.

    When both ``vector_store`` and ``vector_store_factory`` are passed,
    ``vector_store`` wins and the factory is never called. Pass only the
    factory to defer opening until the first call.
    """
    shared_store = vector_store

    def get_store() -> VectorStore:
        nonlocal shared_store
        if shared_store is None:
            if vector_store_factory is not None:
                shared_store = vector_store_factory()
            else:
                shared_store = build_vector_store(settings)
        return shared_store

    return get_store


def build_prompt_repository(settings: Settings) -> PromptRepository:
    return MarkdownPromptRepository(
        settings.prompts.pack_paths,
        default_key=settings.prompts.default_key,
    )


def build_ask_service(chat_model: ChatModel) -> AskService:
    return AskService(chat_model)


def build_ask_knowledge(
    settings: Settings,
    *,
    chat_model: ChatModel | None = None,
    vector_store: VectorStore | None = None,
    prompt_repository: PromptRepository | None = None,
    workspace_id: str | None = None,
    cross_workspace=None,
) -> AskKnowledge:
    """Wire grounded ask from rewrite/retrieve, the ask service, and prompts.

    Generation is wrapped in `AskService` rather than handed to `AskKnowledge`
    raw, so the domain settings allowlist stays in one place.
    """
    ai_runtime = None
    if workspace_id is not None:
        from composition.providers.runtime import build_workspace_ai_runtime

        ai_runtime = build_workspace_ai_runtime(settings, workspace_id=workspace_id)
    if chat_model is None:
        if ai_runtime is not None:
            chat_model = ai_runtime.chat_model()
        else:
            chat_model = build_chat_model(settings)
    if prompt_repository is None:
        prompt_repository = build_prompt_repository(settings)
    rewrite_kwargs: dict[str, object] = {"vector_store": vector_store}
    if workspace_id is not None:
        rewrite_kwargs["workspace_id"] = workspace_id
        rewrite_kwargs["ai_runtime"] = ai_runtime
    rewrite_and_retrieve = build_rewrite_and_retrieve_knowledge(
        settings,
        **rewrite_kwargs,
    )
    return AskKnowledge(
        rewrite_and_retrieve,
        build_ask_service(chat_model),
        prompt_repository,
        default_retrieval_limit=settings.retrieval.limit,
        relevance_threshold=settings.retrieval.relevance_threshold,
        max_input_length=settings.max_input_length,
        keep_retrieved_hits=settings.retrieval.hybrid_enabled,
        cross_workspace=cross_workspace,
    )


def build_invoke_tool(
    settings: Settings, *, chat_model: ChatModel | None = None
) -> InvokeTool:
    """Wire opaque ``InvokeTool`` to the configured domain tool registry.

    Args:
        settings (Settings): Runtime settings including enabled tool packs.
        chat_model (ChatModel | None): Optional; required only when a future
            LLM-backed pack tool needs it. Drive export does not use chat.

    Returns:
        InvokeTool: Generic lookup-and-run use case.
    """
    from composition.google_drive.connection import drive_oauth_ready

    export_render = None
    export_uploader = None
    if (
        "software-delivery" in settings.domain_tools.enabled_packs
        and drive_oauth_ready(settings)
    ):
        from composition.google_drive.connection import (
            DEFAULT_GOOGLE_DRIVE_CONNECTION_ID,
            drive_connection_store,
        )
        from composition.software_delivery.export import render_export_markdown
        from infrastructure.connectors.google_drive.artifact_uploader import (
            GoogleDriveArtifactUploader,
        )

        hub_store = drive_connection_store(settings)
        export_render = render_export_markdown
        export_uploader = GoogleDriveArtifactUploader(
            oauth_settings=settings.google_oauth,
            connection_store=hub_store,
            load_connection=lambda: hub_store.underlying_connection_store().load(
                DEFAULT_GOOGLE_DRIVE_CONNECTION_ID
            ),
        )
    try:
        chat_workspace_id = _require_workspace_id(settings)
    except ConfigurationError:
        chat_workspace_id = None
    xray_importer, xray_load_draft = (
        (None, None)
        if chat_workspace_id is None
        else _xray_tool_collaborators(settings, workspace_id=chat_workspace_id)
    )
    test_file_tags = None
    xray_file_binding = None
    if (
        "software-delivery" in settings.domain_tools.enabled_packs
        and chat_workspace_id is not None
    ):
        from composition.xray_export.test_file_create import build_xray_file_create_binding
        from composition.xray_export.test_file_preview import build_test_file_tags

        test_file_tags = build_test_file_tags(settings)
        xray_file_binding = build_xray_file_create_binding(
            settings, workspace_id=chat_workspace_id
        )
    return InvokeTool(
        build_tool_registry(
            settings,
            chat_model=chat_model,
            export_render=export_render,
            export_uploader=export_uploader,
            xray_importer=xray_importer,
            xray_load_draft=xray_load_draft,
            xray_on_created=(
                None
                if xray_importer is None or chat_workspace_id is None
                else _xray_receipt_recorder(settings, workspace_id=chat_workspace_id)
            ),
            test_file_tags=test_file_tags,
            xray_file_binding=xray_file_binding,
        )
    )


def _xray_tool_collaborators(
    settings: Settings, *, workspace_id: str | None = None
):
    """Return ``(importer, load_draft)`` for Xray export, or ``(None, None)``.

    When process Xray knobs are configured, returns a lazy importer that resolves
    Hub edition/site authorization on each destination call (#569). Registration
    must not require Hub to already be connected.

    Missing Hub Jira credentials and Cloud Xray grants are mapped to
    ``ToolSourceNotConnectedError`` so MCP reports ``source_not_connected`` (#769).
    """
    if (
        "software-delivery" not in settings.domain_tools.enabled_packs
        or not settings.xray.configured
    ):
        return None, None
    try:
        resolved_workspace = (
            workspace_id if workspace_id is not None else _require_workspace_id(settings)
        )
    except ConfigurationError as error:
        logger.warning("Xray test creation disabled: %s", error)
        return None, None

    project_key = settings.xray.project_key
    if project_key is None:
        return None, None

    class _LazyWorkspaceXrayImporter:
        def _client(self):
            from composition.xray_export.destination import authorize_xray_destination
            from composition.xray_export.wiring import build_xray_importer

            try:
                authorize_xray_destination(
                    settings,
                    workspace_id=resolved_workspace,
                    project_key=project_key,
                    caller_project_keys=frozenset({project_key}),
                )
                importer = build_xray_importer(
                    settings, workspace_id=resolved_workspace
                )
            except (
                SourceNotConnectedError,
                SourceReauthorizationRequiredError,
            ) as exc:
                raise ToolSourceNotConnectedError(
                    ToolSourceNotConnectedError.__doc__ or type(exc).__name__
                ) from exc
            if importer is None:
                raise ConfigurationError("Xray is not configured")
            return importer

        def __getattr__(self, name: str):
            client = self._client()
            attr = getattr(client, name)
            if not callable(attr):
                return attr

            def _mapped(*args: object, **kwargs: object):
                try:
                    return attr(*args, **kwargs)
                except (
                    SourceNotConnectedError,
                    SourceReauthorizationRequiredError,
                ) as exc:
                    raise ToolSourceNotConnectedError(
                        ToolSourceNotConnectedError.__doc__ or type(exc).__name__
                    ) from exc

            return _mapped

    def load_draft(draft_id: str):
        from composition.test_design.store import VersionedTestCoverageDraftRepository
        from infrastructure.workspace_store.sql_store import VersionedWorkspaceStore

        return VersionedTestCoverageDraftRepository(
            VersionedWorkspaceStore(
                _workspace_store_path(settings), resolved_workspace
            )
        ).get(draft_id)

    return _LazyWorkspaceXrayImporter(), load_draft


def _xray_receipt_recorder(
    settings: Settings, *, workspace_id: str | None = None
):
    """Record keys created by chat and MCP runs where the Test Design page reads them."""
    from composition.xray_export.receipt_store import (
        VersionedXrayReceiptRepository,
        receipt_recorder,
    )
    from infrastructure.workspace_store.sql_store import VersionedWorkspaceStore

    resolved = (
        workspace_id if workspace_id is not None else _require_workspace_id(settings)
    )
    repository = VersionedXrayReceiptRepository(
        VersionedWorkspaceStore(_workspace_store_path(settings), resolved)
    )
    return receipt_recorder(repository, project_key=settings.xray.project_key or "")

def build_opaque_invoke(
    settings: Settings, *, chat_model: ChatModel | None = None
) -> OpaqueInvoke:
    """Return the tool boundary as a plain callable, results still opaque.

    Exposed so a caller can wrap it — the chat path records one
    ``InvokeToolResponse`` per call — without rebuilding the registry itself.
    """
    invoke_tool = build_invoke_tool(settings, chat_model=chat_model)

    def invoke(tool_name: str, arguments: Mapping[str, object]) -> str:
        from application.contracts import InvokeToolRequest

        return invoke_tool.execute(
            InvokeToolRequest(tool_name, arguments)
        ).result

    return invoke


class _ToolsUnavailableRunner:
    """Tool runner for stacks with no live chat tool chain wired.

    The pack-disabled stack and the deterministic (non-agent) stack both land
    here: only the agent loop can run Drive export.
    """

    def run(self, *args, **kwargs):  # noqa: ANN002, ANN003
        raise RuntimeError("domain tools are not enabled")


def _relevant_retrieve(
    settings: Settings,
    *,
    vector_store: VectorStore | None = None,
    workspace_id: str | None = None,
) -> Callable[[str], tuple[ScoredChunk, ...]]:
    """Bind filter-less cross-source retrieval with the relevance threshold.

    The threshold belongs here rather than in a pack: top-k on a non-empty store
    returns ``k`` chunks for *any* query, so without it "the store returned rows"
    would be mistaken for "we have evidence" — the reasoning
    ``AskKnowledge._relevant`` documents. There is no ``metadata_filters``
    channel, which is what makes narrowing to one source kind structurally
    impossible for the caller.

    In Hybrid mode, raw cosine eligibility is applied inside retrieve before
    fusion; this binder keeps already-qualified hits and does not re-apply the
    raw cosine threshold to fused ranking scores.
    """
    rewrite_kwargs: dict[str, object] = {"vector_store": vector_store}
    if workspace_id is not None:
        rewrite_kwargs["workspace_id"] = workspace_id
        from composition.providers.runtime import build_workspace_ai_runtime

        rewrite_kwargs["ai_runtime"] = build_workspace_ai_runtime(
            settings, workspace_id=workspace_id
        )
    rewrite_and_retrieve = build_rewrite_and_retrieve_knowledge(
        settings,
        **rewrite_kwargs,
    )
    threshold = settings.retrieval.relevance_threshold
    limit = settings.retrieval.limit
    keep_retrieved = settings.retrieval.hybrid_enabled

    def retrieve(query: str) -> tuple[ScoredChunk, ...]:
        from application.contracts import RetrieveRequest

        response = rewrite_and_retrieve.execute(
            RetrieveRequest(query=query, retrieval_limit=limit)
        )
        if keep_retrieved:
            return tuple(response.hits)
        return tuple(hit for hit in response.hits if hit.score >= threshold)

    return retrieve


def build_tool_augmented_ask(
    settings: Settings,
    *,
    chat_model: ChatModel | None = None,
    vector_store: VectorStore | None = None,
    prompt_repository: PromptRepository | None = None,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    short_term_memory: object | None = None,
    client_source_locator: object | None = None,
    clarification_context_store: ClarificationContextStore | None = None,
    workspace_id: str | None = None,
    ai_runtime=None,
    cross_workspace=None,
) -> GroundedAsk:
    """Wire grounded ask with TurnRouter, AskGeneral, and pack workflow signals.

    Always wraps the result in :class:`CorrelatedAsk` so every chat turn — pack
    enabled or not — shares one ``request_id`` across ask / retrieve / tools.

    ``task_prompt`` short-circuits before the router. Pack workflow detection is
    injected as WorkflowSignals; handoffs/actions are built after a ready
    ``tool_workflow`` decision.

    Args:
        settings (Settings): Runtime settings including enabled tool packs.
        chat_model (ChatModel | None): Shared chat adapter; built when absent.
        vector_store (VectorStore | None): Optional shared vector store client.
        prompt_repository (PromptRepository | None): Optional shared prompts.
        provider (str | None): Per-request provider override (same as chat model).
        model (str | None): Per-request model override.
        base_url (str | None): Per-request Ollama base URL override.
        short_term_memory (object | None): Optional
            :class:`~composition.chat.short_term_memory.ShortTermMemoryRuntime`.
            When omitted and the agent loop is on, a fresh runtime is built for
            this stack (tests should inject a shared runtime for continuity).
        client_source_locator: Optional client Issue locator for Test Design
            handoff mismatch checks.
        clarification_context_store: Optional conversation-scoped prior
            clarification context store for follow-up workflow turns.

    Returns:
        GroundedAsk: ``CorrelatedAsk`` around ``ToolAugmentedAsk``.
    """
    from application.ask_general import AskGeneral
    from composition.chat.clarification_context import (
        InMemoryClarificationContextStore,
    )
    from composition.chat.workflow_signals import (
        build_drive_export_workflow_signal,
        build_test_design_workflow_signal,
        build_xray_export_workflow_signal,
    )

    if clarification_context_store is None:
        clarification_context_store = InMemoryClarificationContextStore()

    if ai_runtime is None and workspace_id is not None:
        from composition.providers.runtime import build_workspace_ai_runtime

        ai_runtime = build_workspace_ai_runtime(
            settings, workspace_id=workspace_id
        )

    if chat_model is None:
        if ai_runtime is not None:
            chat_model = ai_runtime.chat_model()
            provider = ai_runtime.resolved("chat").provider
            model = ai_runtime.resolved("chat").model_id
            base_url = ai_runtime.resolved("chat").base_url
        else:
            chat_model = build_chat_model(
                settings, provider=provider, model=model, base_url=base_url
            )
    effective_provider = provider or settings.provider
    ask_general = AskGeneral(
        build_ask_service(chat_model),
        max_input_length=settings.max_input_length,
    )

    ask_kwargs: dict[str, object] = {
        "chat_model": chat_model,
        "vector_store": vector_store,
        "prompt_repository": prompt_repository,
        "cross_workspace": cross_workspace,
    }
    if workspace_id is not None:
        ask_kwargs["workspace_id"] = workspace_id

    if not software_delivery_tools_enabled(settings):
        ask = build_ask_knowledge(settings, **ask_kwargs)

        return CorrelatedAsk(
            ToolAugmentedAsk(
                ask,
                runner=_ToolsUnavailableRunner(),
                signals=(),
                ask_general=ask_general,
                clarification_context_store=clarification_context_store,
            ),
            provider=effective_provider,
        )

    # Pack path uses grounded ask and a second retrieve; share one store so
    # hybrid BM25 hydration runs at most once when the caller did not inject.
    if vector_store is None:
        vector_store = build_vector_store(settings)
        ask_kwargs["vector_store"] = vector_store
    ask = build_ask_knowledge(settings, **ask_kwargs)

    drafts = None
    grounded_ask = None
    xray_export_enabled = False
    runner: ToolRunner = _ToolsUnavailableRunner()
    if settings.domain_tools.agent_loop:
        from application.ask_knowledge_with_agent import AskKnowledgeWithAgent
        from application.retrieval_citation_channel import RetrievalCitationChannel
        from application.retrieve_knowledge_tool import RetrieveKnowledgeTool
        from application.untrusted_text import agent_tool_system_prompt
        from composition.chat.short_term_memory import (
            ShortTermMemoryRuntime,
            build_short_term_memory_runtime,
        )

        runtime = short_term_memory
        if runtime is None:
            runtime = build_short_term_memory_runtime(settings)
        if not isinstance(runtime, ShortTermMemoryRuntime):
            raise TypeError("short_term_memory must be a ShortTermMemoryRuntime")
        try:
            drafts = _agent_draft_repository(settings)
            destinations = _agent_export_destination_repository(settings)
        except ConfigurationError as error:
            # Match short-term memory: missing/invalid workspace degrades so
            # /chat/ask stays available instead of 500.
            logger.warning(
                "Agent draft/destination stores disabled: %s", error
            )

            class _EmptyDrafts:
                def find_by_conversation_id(self, conversation_id: str):
                    del conversation_id
                    return None

            class _EmptyDestinations:
                def get(self, conversation_id: str):
                    del conversation_id
                    return None

            drafts = _EmptyDrafts()
            destinations = _EmptyDestinations()
        # Tools invoke ChatModel through the opaque boundary; record safe RunMeta
        # so latency/tokens reach ToolRunOutcome.run without entering tool JSON.
        # Accumulates ReAct model turns plus any tool ChatModel calls.
        model_calls = RecordingChatModel(chat_model, accumulate=True)
        citation_channel = RetrievalCitationChannel()
        rewrite_kwargs: dict[str, object] = {"vector_store": vector_store}
        if workspace_id is not None:
            rewrite_kwargs["workspace_id"] = workspace_id
            if ai_runtime is not None:
                rewrite_kwargs["ai_runtime"] = ai_runtime
            else:
                from composition.providers.runtime import build_workspace_ai_runtime

                rewrite_kwargs["ai_runtime"] = build_workspace_ai_runtime(
                    settings, workspace_id=workspace_id
                )
        retrieve_tool = RetrieveKnowledgeTool(
            build_rewrite_and_retrieve_knowledge(settings, **rewrite_kwargs),
            citation_channel,
            retrieval_limit=settings.retrieval.limit,
            max_input_length=settings.max_input_length,
            relevance_threshold=settings.retrieval.relevance_threshold,
            keep_retrieved_hits=settings.retrieval.hybrid_enabled,
        )
        agent_api_key: str | None = None
        if ai_runtime is not None:
            chat_profile = ai_runtime.resolved("chat")
            agent_api_key = ai_runtime._secret_for(chat_profile)
        tool_agent = runtime.bind_tool_agent(
            system_prompt=agent_tool_system_prompt(),
            model_factory=_software_delivery_agent_model_factory(
                settings,
                recorder=model_calls,
                provider=provider,
                model=model,
                base_url=base_url,
                api_key=agent_api_key,
            ),
        )
        grounded_ask = AskKnowledgeWithAgent(
            tool_agent,
            retrieve_tool,
            citation_channel,
            max_input_length=settings.max_input_length,
        )
        prepare_xray: PrepareXrayExport | None = None
        if (
            "software-delivery" in settings.domain_tools.enabled_packs
            and settings.xray.configured
            and settings.xray.project_key is not None
            and _xray_tool_collaborators(settings)[0] is not None
        ):
            from composition.xray_export.prepare import prepare_xray_export_call

            xray_drafts = drafts
            project_key = settings.xray.project_key or ""
            xray_export_enabled = True

            def _prepare_xray(conversation_id: str):
                return prepare_xray_export_call(
                    conversation_id=conversation_id,
                    drafts=xray_drafts,
                    project_key=project_key,
                )

            prepare_xray = _prepare_xray

        # Drive export stays retrieval-free: omit retrieve_tool here.
        # Pass retrieve_tool into build_agent_orchestrate only for evidence
        # multi-tool workflows that opt in.
        relevant_kwargs: dict[str, object] = {"vector_store": vector_store}
        if workspace_id is not None:
            relevant_kwargs["workspace_id"] = workspace_id
        runner = PackSoftwareDeliveryChat(
            retrieve=_relevant_retrieve(settings, **relevant_kwargs),
            invoke=build_opaque_invoke(settings, chat_model=model_calls),
            orchestrate=build_agent_orchestrate(
                tool_agent,
                drafts=drafts,
                destinations=destinations,
                prepare_xray=prepare_xray,
            ),
            model_calls=model_calls,
            allow_empty_evidence=True,
            defer_retrieval=True,
            citation_channel=citation_channel,
        )

    from composition.test_design.facade import build_test_design_handoff_from_request

    test_design_workspace_id = (
        workspace_id
        if workspace_id is not None
        else _require_workspace_id(settings)
    )
    test_design_sources = build_test_design_sources(
        settings, workspace_id=test_design_workspace_id
    )
    signals = (
        build_test_design_workflow_signal(
            enabled=True, extract_locator=test_design_sources.extract_locator
        ),
        build_drive_export_workflow_signal(
            export_enabled=settings.domain_tools.agent_loop,
            drafts=drafts,
        ),
        build_xray_export_workflow_signal(
            export_enabled=xray_export_enabled,
            drafts=drafts,
        ),
    )

    def build_handoff(request):
        return build_test_design_handoff_from_request(
            settings=settings,
            request=request,
            sources=test_design_sources,
            source_locator=client_source_locator,  # type: ignore[arg-type]
        )

    return CorrelatedAsk(
        ToolAugmentedAsk(
            ask,
            runner=runner,
            signals=signals,
            ask_general=ask_general,
            pack_id="software-delivery",
            build_test_design_handoff=build_handoff,
            clarification_context_store=clarification_context_store,
            grounded_ask=grounded_ask,
            test_design_providers=test_design_sources.providers,
        ),
        provider=effective_provider,
    )


def _software_delivery_agent_model_factory(
    settings: Settings,
    *,
    recorder: RecordingChatModel | None = None,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
):
    """Return a LangChain chat model factory with ``bind_tools`` for the agent.

    When *api_key* is provided (workspace vault / env-fallback secret), it is
    preferred over process env keys so the agent loop matches plain chat (#464).
    Otherwise validates via the same ``_build_*`` helpers as live chat.

    Args:
        settings (Settings): Process settings for provider defaults.
        recorder (RecordingChatModel | None): Optional RunMeta accumulator.
        provider (str | None): Per-request provider override.
        model (str | None): Per-request model override.
        base_url (str | None): Per-request Ollama base URL override.
        api_key (str | None): Vault or env-fallback secret for the chat profile.

    Returns:
        Callable: Zero-arg factory producing an observing chat model with tools.
    """

    def factory(**_kwargs: object):
        from domain.errors import ProviderError

        effective = provider or settings.provider
        require_provider_purpose(effective, "chat")
        builder = _CHAT_MODELS.get(effective)
        if builder is None:
            raise UnknownProviderError("Unknown provider.")
        if api_key is None and effective != "ollama":
            # Validate via chat builders (discard adapter; keep typed config errors).
            _ = builder(settings, model, base_url)

        try:
            inner, model_name = _agent_langchain_model(
                settings,
                provider=effective,
                model=model,
                base_url=base_url,
                api_key=api_key,
            )
        except (
            MissingProviderCredentialsError,
            ProviderError,
            UnknownProviderError,
        ):
            raise
        except Exception as exc:
            raise ProviderError(
                "The tool-calling agent provider could not be reached."
            ) from exc

        return _ObservingChatOpenAI(
            inner, recorder=recorder, model_name=model_name
        )

    return factory


def _agent_langchain_model(
    settings: Settings,
    *,
    provider: str,
    model: str | None,
    base_url: str | None,
    api_key: str | None = None,
) -> tuple[object, str]:
    """Build the LangChain chat client the agent loop binds tools onto."""
    from langchain_openai import ChatOpenAI
    from pydantic import SecretStr

    if provider == "ollama":
        config = _ollama_runtime_config(settings, model=model, base_url=base_url)
        if not config.base_url or not config.model:
            raise MissingProviderCredentialsError(
                "Missing OLLAMA_BASE_URL or OLLAMA_MODEL."
            )
        base = config.base_url.rstrip("/")
        return (
            ChatOpenAI(
                model=config.model,
                api_key=SecretStr("ollama"),
                base_url=f"{base}/v1",
                timeout=config.timeout,
            ),
            config.model,
        )
    if provider == "openrouter":
        config = _openrouter_runtime_config(settings, model=model)
        key = api_key if api_key is not None else config.api_key
        if not key or not config.model:
            raise MissingProviderCredentialsError(
                "Missing OPENROUTER_API_KEY or OPENROUTER_MODEL."
            )
        return (
            ChatOpenAI(
                model=config.model,
                api_key=SecretStr(key),
                base_url=base_url or config.base_url,
                timeout=config.timeout,
            ),
            config.model,
        )
    if provider == "openai":
        config = _openai_runtime_config(settings, model=model)
        key = api_key if api_key is not None else config.api_key
        if not key or not config.model:
            raise MissingProviderCredentialsError(
                "Missing OPENAI_API_KEY or OPENAI_MODEL."
            )
        return (
            ChatOpenAI(
                model=config.model,
                api_key=SecretStr(key),
                timeout=config.timeout,
            ),
            config.model,
        )
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        config = _anthropic_runtime_config(settings, model=model)
        key = api_key if api_key is not None else config.api_key
        if not key or not config.model:
            raise MissingProviderCredentialsError(
                "Missing ANTHROPIC_API_KEY or ANTHROPIC_MODEL."
            )
        return (
            ChatAnthropic(
                model=config.model,
                api_key=key,
                timeout=config.timeout,
            ),
            config.model,
        )
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        config = _gemini_runtime_config(settings, model=model)
        key = api_key if api_key is not None else config.api_key
        if not key or not config.model:
            raise MissingProviderCredentialsError(
                "Missing GEMINI_API_KEY or GEMINI_MODEL."
            )
        return (
            ChatGoogleGenerativeAI(
                model=config.model,
                google_api_key=key,
                timeout=config.timeout,
            ),
            config.model,
        )
    raise UnknownProviderError("Unknown provider.")


class _ObservingChatOpenAI:
    """Wrap a LangChain chat model so each invoke updates ``RecordingChatModel``.

    Only ``bind_tools`` and ``invoke`` are forwarded: those are the methods
    ``LangGraphToolAgent`` uses. Other LangChain surfaces (``stream``, ``batch``)
    raise ``AttributeError`` rather than silently bypassing the recorder.
    """

    def __init__(
        self,
        inner: object,
        *,
        recorder: RecordingChatModel | None,
        model_name: str | None,
    ) -> None:
        self._inner = inner
        self._recorder = recorder
        self._model_name = model_name

    def bind_tools(
        self, tools: Sequence[object], *args: object, **kwargs: object
    ) -> "_ObservingChatOpenAI":
        bound = self._inner.bind_tools(tools, *args, **kwargs)  # type: ignore[attr-defined]
        return _ObservingChatOpenAI(
            bound, recorder=self._recorder, model_name=self._model_name
        )

    def invoke(self, messages: object, **kwargs: object) -> object:
        import time

        from application.contracts import RunMeta
        from domain.errors import ProviderError
        from domain.models import Usage

        started = time.perf_counter()
        result: object | None = None
        error_type: str | None = None
        try:
            result = self._inner.invoke(messages, **kwargs)  # type: ignore[attr-defined]
            return result
        except ProviderError:
            error_type = "ProviderError"
            raise
        except Exception as exc:
            error_type = type(exc).__name__
            raise ProviderError(
                "The tool-calling agent provider could not be reached."
            ) from exc
        finally:
            if self._recorder is not None:
                latency_ms = int((time.perf_counter() - started) * 1000)
                usage = None
                if result is not None:
                    usage_meta = getattr(result, "usage_metadata", None)
                    if isinstance(usage_meta, Mapping):
                        usage = Usage(
                            prompt_tokens=usage_meta.get("input_tokens"),  # type: ignore[arg-type]
                            completion_tokens=usage_meta.get("output_tokens"),  # type: ignore[arg-type]
                            total_tokens=usage_meta.get("total_tokens"),  # type: ignore[arg-type]
                        )
                self._recorder.record(
                    RunMeta(
                        model=self._model_name,
                        latency_ms=latency_ms,
                        usage=usage,
                        settings={},
                        error_type=error_type,
                    )
                )


def probe_ollama(settings: Settings, base_url: str) -> dict:
    """Reachability check, with the timeout taken from settings."""
    return _probe_ollama(base_url, settings.ollama.timeout)
