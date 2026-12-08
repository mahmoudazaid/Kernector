"""Configuration loaded at the edge. Only the composition root calls load_settings()."""

from __future__ import annotations

import base64
import binascii
import os
import re
from dataclasses import dataclass, field, replace
from urllib.parse import urlparse

from dotenv import load_dotenv
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]

@dataclass(frozen=True, slots=True)
class OpenRouterSettings:
    api_key: str | None
    base_url: str | None
    model: str | None
    models: tuple[str, ...]
    embedding_model: str
    rewrite_model: str | None
    timeout: float


@dataclass(frozen=True, slots=True)
class OllamaSettings:
    base_url: str | None
    model: str | None
    timeout: float


@dataclass(frozen=True, slots=True)
class OpenAISettings:
    """Temporary env bootstrap for OpenAI until workspace SQL profiles (#463–#466)."""

    api_key: str | None
    model: str | None
    embedding_model: str
    timeout: float


@dataclass(frozen=True, slots=True)
class AnthropicSettings:
    """Temporary env bootstrap for Anthropic until workspace SQL profiles (#463–#466)."""

    api_key: str | None
    model: str | None
    timeout: float


@dataclass(frozen=True, slots=True)
class GeminiSettings:
    """Temporary env bootstrap for Gemini until workspace SQL profiles (#463–#466)."""

    api_key: str | None
    model: str | None
    embedding_model: str
    timeout: float


@dataclass(frozen=True, slots=True)
class CredentialVaultSettings:
    """Deployment master key for workspace AI credential encryption (#461).

    Optional on Settings so unrelated commands can load configuration. Vault
    adapters fail closed when constructing ``SecretCrypto`` without a valid
    key. Master-key migration / re-encryption is outside #461.
    """

    master_key: bytes | None
    key_version: int | None

    def __repr__(self) -> str:
        key = "REDACTED" if self.master_key is not None else None
        return (
            f"CredentialVaultSettings(master_key={key!r}, "
            f"key_version={self.key_version!r})"
        )


@dataclass(frozen=True, slots=True)
class ChunkingSettings:
    chunk_size: int
    chunk_overlap: int

@dataclass(frozen=True, slots=True)
class ChromaSettings:
    persist_path: Path
    collection: str


@dataclass(frozen=True, slots=True)
class KnowledgeSettings:
    corpus_path: Path


@dataclass(frozen=True, slots=True)
class DocumentCatalogSettings:
    """Uploaded-document catalog adapter configuration.

    Args:
        sql_path (Path | None): SQLite file used by the SQL catalog adapter.
            ``None`` when ``DOCUMENT_CATALOG_SQL_PATH`` is blank; rejected when
            composition builds the catalog.
        workspace_id (str | None): Bound SQL workspace identity. Stored as the
            stripped env value when present (including malformed values);
            validated when composition builds the catalog.
    """

    sql_path: Path | None
    workspace_id: str | None


@dataclass(frozen=True, slots=True)
class UploadBlobSettings:
    """Filesystem root for original uploaded document bytes.

    Args:
        root (Path): Directory holding one flat file per ``source_id``.
            Created on first ``put``, never at settings load.
    """

    root: Path


@dataclass(frozen=True, slots=True)
class PromptSettings:
    pack_paths: tuple[Path, ...]
    default_key: str | None = None


@dataclass(frozen=True, slots=True)
class RetrievalSettings:
    """How much evidence to fetch, and how close it must be to count.

    `relevance_threshold` is always a raw cosine similarity floor in
    [-1.0, 1.0], matching `VectorStore.search` scores. The default of 0.0
    discards only actively dissimilar vector chunks. Raising it is what makes
    the insufficient-knowledge path fire on merely-unrelated results; the right
    number depends on the embedding model and corpus — measure the score
    spread over known on-topic and off-topic queries before setting it.

    When `hybrid_enabled` is true, that same value is applied as the vector-
    channel eligibility floor *before* normalization and fusion. Hybrid hit
    scores returned to ask/tool paths are fused ranking scores in [0, 1], not
    absolute relevance probabilities — do not reinterpret
    `relevance_threshold` against those fused values. Lexical eligibility is
    controlled by BM25 token overlap, not this cosine floor.

    `hybrid_alpha` weights BM25 (1 = BM25 only, 0 = vector only).
    """

    limit: int
    relevance_threshold: float
    hybrid_enabled: bool = False
    hybrid_alpha: float = 0.5


@dataclass(frozen=True, slots=True)
class DomainToolSettings:
    """Optional executable domain tool packs enabled at composition time.

    Args:
        enabled_packs (tuple[str, ...]): Pack ids from ``DOMAIN_TOOL_PACKS``.
        agent_loop (bool): When true, Software Delivery chat uses the LangGraph
            agent orchestrator instead of the deterministic #170 chain. Default
            false — do not flip until the agent path is proven.
    """

    enabled_packs: tuple[str, ...]
    agent_loop: bool = False


@dataclass(frozen=True, slots=True)
class McpSettings:
    """MCP Streamable HTTP transport settings (profile-bearer auth #324).

    Args:
        allowed_hosts: Required Host allowlist for transport security.
        allowed_origins: Exact Origin allowlist (missing Origin still allowed).
    """

    allowed_hosts: tuple[str, ...]
    allowed_origins: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class HttpAdapterSettings:
    """HTTP presentation adapter flags (CORS). Loaded with the rest of Settings."""

    dev_cors: bool
    cors_origins: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AuthSettings:
    """Local user auth (#182 / #447): SQLite path, session TTL, CSRF, lockout."""

    sql_path: Path
    session_ttl_seconds: int
    csrf_key: bytes
    trusted_origins: tuple[str, ...]
    login_max_failures: int
    login_lockout_seconds: int
    cookie_name: str = "kernector_session"
    workspace_bootstrap: bool = False


@dataclass(frozen=True, slots=True)
class GoogleDriveSettings:
    """Optional Google Drive connector configuration.

    Credential JSON is never loaded into Settings; only the path is stored.
    Presence of the path and folder ID is validated when the connector is built.

    Args:
        service_account_file (Path | None): Path to a service-account JSON key.
        folder_id (str | None): Drive folder whose direct children are synced.
        page_size (int): Drive list page size, from 1 to 1000 inclusive.
    """

    service_account_file: Path | None = None
    folder_id: str | None = None
    page_size: int = 100


@dataclass(frozen=True, slots=True)
class GitHubSettings:
    """GitHub connector configuration. Tokens are never persisted by settings."""

    token: str | None = None
    owner: str | None = None
    repo: str | None = None
    ref: str = "HEAD"
    include_paths: tuple[str, ...] = ()
    exclude_paths: tuple[str, ...] = ()
    extensions: tuple[str, ...] = (".md", ".py", ".txt")
    filename_globs: tuple[str, ...] = ()
    max_file_bytes: int = 512 * 1024
    max_repositories: int = 16
    project_owner: str | None = None
    project_number: int | None = None
    page_size: int = 100
    connector_id: str | None = None


@dataclass(frozen=True, slots=True)
class RagJudgeSettings:
    """Independent Judge model configuration. Never defaulted from LLM_PROVIDER.

    Args:
        provider (str | None): ``openrouter`` or ``ollama``. Required for live Judge.
        model (str | None): Judge model id. Required for live Judge.
        base_url (str | None): Optional provider-specific override.
        seed (int | None): Optional seed; sent only when the provider allows it.
    """

    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    seed: int | None = None


JUDGE_SEED_CAPABLE_PROVIDERS = frozenset({"openrouter"})


def _judge_env_ready(settings: Settings) -> bool:
    """Return whether legacy ``RAG_JUDGE_*`` env is enough for transitional readiness."""
    judge = settings.rag_judge
    if not judge.provider or not judge.model:
        return False
    if judge.provider == "openrouter":
        base = judge.base_url or settings.openrouter.base_url
        return bool(settings.openrouter.api_key and base)
    if judge.provider == "ollama":
        base = judge.base_url or settings.ollama.base_url
        return bool(base)
    return False


def _judge_settings_ready(settings: Settings) -> bool:
    """Return whether an eligible System AI Settings Judge pair is configured (#576).

    Builds the SQL registry directly (no ``composition`` import) so
    infrastructure stays inside its layer boundary.
    """
    try:
        from infrastructure.providers.secret_crypto import SecretCrypto
        from infrastructure.providers.sql_system_ai_providers import (
            SqlSystemAiProvidersRepository,
        )

        path = settings.document_catalog.sql_path
        if path is None:
            return False
        vault = settings.credential_vault
        crypto = None
        if vault.master_key is not None and vault.key_version is not None:
            crypto = SecretCrypto(
                master_key=vault.master_key, key_version=vault.key_version
            )
        repo = SqlSystemAiProvidersRepository(path, crypto=crypto)
        defaults = repo.get_defaults()
        if not defaults.judge_provider or not defaults.judge_model:
            return False
        eligible = {
            model.model_id
            for model in repo.list_eligible_default_models(
                defaults.judge_provider, purpose="judge"
            )
        }
        return defaults.judge_model in eligible
    except Exception:
        return False


def judge_config_ready(settings: Settings) -> bool:
    """Return whether Judge is ready via Settings **or** transitional env (#576).

    Construction still resolves Settings-only; env-only readiness does not build
    an env-backed Judge. Legacy ``RAG_JUDGE_*`` remains until #577.

    Args:
        settings (Settings): Loaded process settings.

    Returns:
        bool: True when an eligible Settings Judge pair exists, or when
        independent ``RAG_JUDGE_*`` env (+ credentials) is present.
        Never infers provider from ``LLM_PROVIDER``.
    """
    if _judge_settings_ready(settings):
        return True
    return _judge_env_ready(settings)


def live_answer_config_ready(settings: Settings) -> bool:
    """Return whether live RAG (answer model, embeddings, rewrite) can be built.

    Args:
        settings (Settings): Loaded process settings.

    Returns:
        bool: True when answer provider credentials, embeddings, and rewrite
        config are present.
    """
    if settings.provider == "openrouter":
        answer_ok = bool(
            settings.openrouter.api_key
            and settings.openrouter.base_url
            and settings.openrouter.model
        )
    elif settings.provider == "ollama":
        answer_ok = bool(settings.ollama.base_url and settings.ollama.model)
    else:
        return False
    embeddings_ok = bool(
        settings.openrouter.api_key
        and settings.openrouter.base_url
        and settings.openrouter.embedding_model
    )
    rewrite_ok = bool(
        settings.openrouter.api_key
        and settings.openrouter.base_url
        and settings.openrouter.rewrite_model
    )
    return answer_ok and embeddings_ok and rewrite_ok


def judge_complete_kwargs(
    settings: Settings, *, provider: str | None = None
) -> tuple[dict[str, object], int | None]:
    """Build ``ChatModel.complete`` settings for the Judge.

    Always requests ``temperature=0``. Sends ``seed`` only when the effective
    Judge provider is on ``JUDGE_SEED_CAPABLE_PROVIDERS``.

    Args:
        settings (Settings): Loaded process settings.
        provider (str | None): Resolved Settings Judge provider. When omitted,
            falls back to transitional ``RAG_JUDGE_PROVIDER`` (injected-override
            / env-only paths).

    Returns:
        tuple[dict[str, object], int | None]: Complete kwargs and the seed
        actually applied (``None`` when dropped).
    """
    payload: dict[str, object] = {"temperature": 0}
    seed = settings.rag_judge.seed
    applied: int | None = None
    effective_provider = (
        provider if provider is not None else settings.rag_judge.provider
    )
    if seed is not None and effective_provider in JUDGE_SEED_CAPABLE_PROVIDERS:
        payload["seed"] = seed
        applied = seed
    return payload, applied


@dataclass(frozen=True, slots=True)
class GoogleOAuthSettings:
    """User OAuth for the Next.js Drive connection (not the CLI service account).

    Client secret is never exposed on HTTP responses. Token JSON is stored at
    ``token_path`` and is not loaded into this dataclass.

    Args:
        client_id (str | None): Google OAuth client ID.
        client_secret (str | None): Google OAuth client secret.
        redirect_uri (str | None): Exact allow-listed callback URL.
        frontend_redirect (str | None): Knowledge Hub URL after the callback.
        token_path (Path): Server-side connection file (refresh token + metadata).
        state_path (Path): Single-use CSRF state file.
        state_ttl_seconds (int): How long an issued ``state`` remains valid.
    """

    client_id: str | None = None
    client_secret: str | None = None
    redirect_uri: str | None = None
    frontend_redirect: str | None = None
    token_path: Path = field(
        default_factory=lambda: _PROJECT_ROOT / "data" / "google-oauth-connection.json"
    )
    state_path: Path = field(
        default_factory=lambda: _PROJECT_ROOT / "data" / "google-oauth-state.json"
    )
    state_ttl_seconds: int = 600

    def __repr__(self) -> str:
        return (
            "GoogleOAuthSettings("
            f"client_id={self.client_id!r}, client_secret='***', "
            f"redirect_uri={self.redirect_uri!r}, "
            f"frontend_redirect={self.frontend_redirect!r}, "
            f"token_path={self.token_path!r}, state_path={self.state_path!r}, "
            f"state_ttl_seconds={self.state_ttl_seconds})"
        )


@dataclass(frozen=True, slots=True)
class GitHubOAuthSettings:
    """User OAuth for the GitHub connector.

    Client secret is never exposed on HTTP responses. Token JSON at
    ``token_path`` is legacy-only; the live grant/state SQLite is derived as
    ``token_path.with_suffix('.sqlite')``. ``state_path`` is deprecated.
    """

    client_id: str | None = None
    client_secret: str | None = None
    redirect_uri: str | None = None
    frontend_redirect: str | None = None
    token_path: Path = field(
        default_factory=lambda: _PROJECT_ROOT / "data" / "github-oauth-connection.json"
    )
    state_path: Path = field(
        default_factory=lambda: _PROJECT_ROOT / "data" / "github-oauth-state.json"
    )
    state_ttl_seconds: int = 600
    legacy_import_workspace_id: str | None = None

    def __repr__(self) -> str:
        return (
            "GitHubOAuthSettings("
            f"client_id={self.client_id!r}, client_secret='***', "
            f"redirect_uri={self.redirect_uri!r}, "
            f"frontend_redirect={self.frontend_redirect!r}, "
            f"token_path={self.token_path!r}, state_path={self.state_path!r}, "
            f"state_ttl_seconds={self.state_ttl_seconds}, "
            f"legacy_import_workspace_id={self.legacy_import_workspace_id!r})"
        )


@dataclass(frozen=True, slots=True)
class JiraSettings:
    """Jira connector sync limits. Credentials live in the OAuth grant file.

    Args:
        include_comments (bool): Include issue comments in connector sync.
        page_size (int): Page size for Jira list calls.
        max_issues (int): Maximum issues read in one sync.
        acceptance_criteria_field (str | None): Cloud Test Design custom field
            id (``customfield_<digits>``). Data Center uses its own setting.
    """

    include_comments: bool = False
    page_size: int = 100
    max_issues: int = 5000
    acceptance_criteria_field: str | None = None


@dataclass(frozen=True, slots=True)
class JiraOAuthSettings:
    """Atlassian OAuth 2.0 (3LO) for the Jira connector.

    Client secret is never exposed on HTTP responses. Live grants and CSRF
    state are stored in catalog SQLite (``DOCUMENT_CATALOG_SQL_PATH``).
    ``token_path`` is the legacy JSON import source only; ``state_path`` is
    deprecated for live state.
    """

    client_id: str | None = None
    client_secret: str | None = None
    redirect_uri: str | None = None
    frontend_redirect: str | None = None
    token_path: Path = field(
        default_factory=lambda: _PROJECT_ROOT / "data" / "jira-oauth-connection.json"
    )
    state_path: Path = field(
        default_factory=lambda: _PROJECT_ROOT / "data" / "jira-oauth-state.json"
    )
    state_ttl_seconds: int = 600

    def __repr__(self) -> str:
        return (
            "JiraOAuthSettings("
            f"client_id={self.client_id!r}, client_secret='***', "
            f"redirect_uri={self.redirect_uri!r}, "
            f"frontend_redirect={self.frontend_redirect!r}, "
            f"token_path={self.token_path!r}, state_path={self.state_path!r}, "
            f"state_ttl_seconds={self.state_ttl_seconds})"
        )


@dataclass(frozen=True, slots=True)
class JiraDataCenterOAuthSettings:
    """Incoming application-link OAuth 2.0 for Hub Connect (Jira DC 8.22+).

    All three of client_id, client_secret, and redirect_uri are required together.
    The client secret is never returned on HTTP responses or logged. Hub frontend
    redirect reuses ``JIRA_OAUTH_FRONTEND_REDIRECT`` / Cloud Hub redirect behavior;
    there is no ``JIRA_DC_OAUTH_FRONTEND_REDIRECT``.
    """

    client_id: str
    client_secret: str
    redirect_uri: str

    def __repr__(self) -> str:
        return (
            "JiraDataCenterOAuthSettings("
            f"client_id={self.client_id!r}, client_secret='***', "
            f"redirect_uri={self.redirect_uri!r})"
        )


@dataclass(frozen=True, slots=True)
class JiraDataCenterSettings:
    """Jira Data Center / Server for Hub Connect and optional env PAT fallback.

    Present only when ``JIRA_DC_BASE_URL`` or ``JIRA_DC_TOKEN`` is set (or when
    complete ``JIRA_DC_OAUTH_*`` forces BASE_URL). Hub routes never fall back to
    ``JIRA_DC_TOKEN``. The env token and OAuth client secret are never returned on
    HTTP responses, logged, or written to ``state_path``.
    """

    base_url: str | None = None
    token: str | None = None
    allow_http: bool = False
    state_path: Path = field(
        default_factory=lambda: _PROJECT_ROOT / "data" / "jira-dc-connection.json"
    )
    acceptance_criteria_field: str | None = None
    oauth: JiraDataCenterOAuthSettings | None = None

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.token)

    def __repr__(self) -> str:
        return (
            "JiraDataCenterSettings("
            f"base_url={self.base_url!r}, token='***', "
            f"allow_http={self.allow_http}, state_path={self.state_path!r}, "
            f"acceptance_criteria_field={self.acceptance_criteria_field!r}, "
            f"oauth={self.oauth!r})"
        )


@dataclass(frozen=True, slots=True)
class XraySettings:
    """Xray test creation; disabled unless ``XRAY_DEPLOYMENT`` is set.

    Process ``XRAY_DEPLOYMENT`` enables Xray and loads Cloud client credentials
    when set to ``cloud``. The workspace Hub Jira edition selects the Cloud vs
    Server/Data Center adapter at runtime (#569); Server/DC takes its base URL
    and bearer from Hub workspace config and the catalog vault, not process
    ``JIRA_DC_*``. The client secret is never returned on HTTP responses or
    logged. The test file tag names (#396), the default component and the story
    issue types (#397) load even when Xray is disabled. ``jira_cloud_id`` names
    the single Jira Cloud site the process ``XRAY_CLIENT_*`` credentials were
    issued for (#569).
    """

    deployment: str | None = None
    project_key: str | None = None
    link_type: str = "Test"
    client_id: str | None = None
    client_secret: str | None = None
    cloud_base_url: str = "https://xray.cloud.getxray.app"
    jira_cloud_id: str | None = None
    test_tag: str = "XRay"
    story_tag: str = "Story"
    manual_tags: tuple[str, ...] = ("manual", "scaffold")
    default_component: str | None = None
    story_issue_types: tuple[str, ...] = ("Story",)
    link_direction: str = "outward"
    new_file_name_template: str = "{epic_summary}__{story_summary}"

    @property
    def configured(self) -> bool:
        return self.deployment is not None and self.project_key is not None

    def __repr__(self) -> str:
        return (
            "XraySettings("
            f"deployment={self.deployment!r}, project_key={self.project_key!r}, "
            f"link_type={self.link_type!r}, client_id={self.client_id!r}, "
            f"client_secret='***', cloud_base_url={self.cloud_base_url!r}, "
            f"jira_cloud_id={self.jira_cloud_id!r}, "
            f"test_tag={self.test_tag!r}, story_tag={self.story_tag!r}, "
            f"manual_tags={self.manual_tags!r}, "
            f"default_component={self.default_component!r}, "
            f"story_issue_types={self.story_issue_types!r}, "
            f"link_direction={self.link_direction!r}, "
            f"new_file_name_template={self.new_file_name_template!r})"
        )


@dataclass(frozen=True, slots=True)
class Settings:
    provider: str
    max_input_length: int
    max_upload_bytes: int
    openrouter: OpenRouterSettings
    ollama: OllamaSettings
    openai: OpenAISettings
    anthropic: AnthropicSettings
    gemini: GeminiSettings
    credential_vault: CredentialVaultSettings
    chunking: ChunkingSettings
    chroma: ChromaSettings
    knowledge: KnowledgeSettings
    document_catalog: DocumentCatalogSettings
    upload_blobs: UploadBlobSettings
    prompts: PromptSettings
    retrieval: RetrievalSettings
    domain_tools: DomainToolSettings
    http: HttpAdapterSettings
    workspace_ai_env_fallback: bool = False
    workspace_ai_env_fallback_workspace_id: str | None = None
    google_drive: GoogleDriveSettings = field(default_factory=GoogleDriveSettings)
    github: GitHubSettings = field(default_factory=GitHubSettings)
    rag_judge: RagJudgeSettings = field(default_factory=RagJudgeSettings)
    google_oauth: GoogleOAuthSettings = field(default_factory=GoogleOAuthSettings)
    github_oauth: GitHubOAuthSettings = field(default_factory=GitHubOAuthSettings)
    jira: JiraSettings = field(default_factory=JiraSettings)
    jira_oauth: JiraOAuthSettings = field(default_factory=JiraOAuthSettings)
    jira_data_center: JiraDataCenterSettings | None = None
    # Always loaded so Hub-routed DC Test Design keeps AC under Cloud XOR (#568).
    jira_dc_acceptance_criteria_field: str | None = None
    xray: XraySettings = field(default_factory=XraySettings)
    auth: AuthSettings = field(
        default_factory=lambda: AuthSettings(
            sql_path=_PROJECT_ROOT / "data" / "auth" / "auth.sqlite",
            session_ttl_seconds=60 * 60 * 24 * 7,
            csrf_key=b"dev-only-change-me-auth-csrf-key!!",
            trusted_origins=("http://localhost:3000",),
            login_max_failures=5,
            login_lockout_seconds=900,
        )
    )

def load_settings() -> Settings:
    """Read the environment once. The composition root is the only caller."""
    load_dotenv(override=False)
    max_input_length = _env_int("MAX_INPUT_LENGTH", "10000")
    if max_input_length <= 0:
        raise ValueError(f"MAX_INPUT_LENGTH must be > 0, got {max_input_length}")
    max_upload_bytes = _env_int("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024))
    if max_upload_bytes <= 0:
        raise ValueError(f"MAX_UPLOAD_BYTES must be > 0, got {max_upload_bytes}")
    jira_oauth = _load_jira_oauth_settings()
    jira_dc_acceptance_criteria_field = _optional_jira_custom_field(
        "JIRA_DC_ACCEPTANCE_CRITERIA_FIELD"
    )
    jira_data_center = _load_jira_data_center_settings(
        acceptance_criteria_field=jira_dc_acceptance_criteria_field
    )
    if jira_data_center is not None and (jira_oauth.client_id or jira_oauth.client_secret):
        # v1 deployment constraint only — not a permanent domain invariant.
        # A future connector_type / Settings design may allow both.
        raise ValueError(
            "JIRA_DC_BASE_URL/JIRA_DC_TOKEN and JIRA_OAUTH_CLIENT_ID/JIRA_OAUTH_CLIENT_SECRET "
            "are mutually exclusive (v1 deployment constraint): configure Jira Cloud or "
            "Jira Data Center, not both"
        )
    # #531: WORKSPACE_AI_ENV_FALLBACK* are ignored leftovers (safe for upgrades).
    workspace_ai_env_fallback = False
    return Settings(
        provider=os.getenv("LLM_PROVIDER", "openrouter").lower(),
        max_input_length=max_input_length,
        max_upload_bytes=max_upload_bytes,
        openrouter=OpenRouterSettings(
            api_key=os.getenv("OPENROUTER_API_KEY"),
            base_url=os.getenv("OPENROUTER_BASE_URL"),
            model=os.getenv("OPENROUTER_MODEL"),
            models=_csv(os.getenv("OPENROUTER_MODELS", "")),
            embedding_model=os.getenv(
                "OPENROUTER_EMBEDDING_MODEL", "qwen/qwen3-embedding-8b"
            ),
            rewrite_model=os.getenv("OPENROUTER_REWRITE_MODEL")
            or os.getenv("OPENROUTER_MODEL"),
            timeout=float(os.getenv("OPENROUTER_TIMEOUT", "120")),
        ),
        ollama=OllamaSettings(
            base_url=os.getenv("OLLAMA_BASE_URL"),
            model=os.getenv("OLLAMA_MODEL"),
            timeout=float(os.getenv("OLLAMA_TIMEOUT", "120")),
        ),
        openai=OpenAISettings(
            api_key=os.getenv("OPENAI_API_KEY"),
            model=os.getenv("OPENAI_MODEL"),
            embedding_model=os.getenv(
                "OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"
            ),
            timeout=float(os.getenv("OPENAI_TIMEOUT", "120")),
        ),
        anthropic=AnthropicSettings(
            api_key=os.getenv("ANTHROPIC_API_KEY"),
            model=os.getenv("ANTHROPIC_MODEL"),
            timeout=float(os.getenv("ANTHROPIC_TIMEOUT", "120")),
        ),
        gemini=GeminiSettings(
            api_key=os.getenv("GEMINI_API_KEY"),
            model=os.getenv("GEMINI_MODEL"),
            embedding_model=os.getenv(
                "GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-2"
            ),
            timeout=float(os.getenv("GEMINI_TIMEOUT", "120")),
        ),
        credential_vault=_load_credential_vault_settings(),
        chunking=_load_chunking_settings(),
        chroma=_load_chroma_settings(),
        knowledge=_load_knowledge_settings(),
        document_catalog=_load_document_catalog_settings(),
        upload_blobs=_load_upload_blob_settings(),
        prompts=_load_prompt_settings(),
        retrieval=_load_retrieval_settings(),
        domain_tools=_load_domain_tool_settings(),
        http=_load_http_adapter_settings(),
        workspace_ai_env_fallback=workspace_ai_env_fallback,
        workspace_ai_env_fallback_workspace_id=None,
        google_drive=_load_google_drive_settings(),
        github=_load_github_settings(),
        rag_judge=_load_rag_judge_settings(),
        google_oauth=_load_google_oauth_settings(),
        github_oauth=_load_github_oauth_settings(),
        jira=_load_jira_settings(),
        jira_oauth=jira_oauth,
        jira_data_center=jira_data_center,
        jira_dc_acceptance_criteria_field=jira_dc_acceptance_criteria_field,
        xray=_load_xray_settings(),
        auth=_load_auth_settings(),
    )


def _csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


def _load_credential_vault_settings() -> CredentialVaultSettings:
    """Load optional vault master key (base64 → exactly 32 bytes) and version."""
    raw_key = (os.getenv("WORKSPACE_CREDENTIAL_MASTER_KEY") or "").strip()
    raw_version = (os.getenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION") or "").strip()
    if not raw_key and not raw_version:
        return CredentialVaultSettings(master_key=None, key_version=None)
    if not raw_key or not raw_version:
        raise ValueError(
            "WORKSPACE_CREDENTIAL_MASTER_KEY and "
            "WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION must be set together"
        )
    try:
        key_version = int(raw_version)
    except ValueError as error:
        raise ValueError(
            "WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION must be an integer, "
            f"got {raw_version!r}"
        ) from error
    if key_version < 1:
        raise ValueError(
            "WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION must be a positive integer"
        )
    try:
        master_key = base64.b64decode(raw_key, validate=True)
    except binascii.Error as error:
        raise ValueError(
            "WORKSPACE_CREDENTIAL_MASTER_KEY must be valid base64"
        ) from error
    if len(master_key) != 32:
        raise ValueError(
            "WORKSPACE_CREDENTIAL_MASTER_KEY must decode to exactly 32 bytes"
        )
    return CredentialVaultSettings(master_key=master_key, key_version=key_version)


def _env_int(name: str, default: str) -> int:
    raw = os.getenv(name, default)
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


def _load_chunking_settings() -> ChunkingSettings:
    chunk_size = _env_int("CHUNK_SIZE", "500")
    chunk_overlap = _env_int("CHUNK_OVERLAP", "50")
    if chunk_size <= 0:
        raise ValueError(f"CHUNK_SIZE must be > 0, got {chunk_size}")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError(
            "CHUNK_OVERLAP must satisfy 0 <= overlap < CHUNK_SIZE, "
            f"got overlap={chunk_overlap}, size={chunk_size}"
        )
    return ChunkingSettings(chunk_size=chunk_size, chunk_overlap=chunk_overlap)

def _resolve_under_project_root(raw: str) -> Path:
    """Expand `~`, keep absolute paths, resolve relative ones against the repo root.

    Deliberately not resolved against the CWD, so paths land in the same place
    whether the app is launched from the repo root or elsewhere.
    """
    path = Path(raw).expanduser()
    return path if path.is_absolute() else _PROJECT_ROOT / path


def _require_google_oauth_json_path(path: Path, env_name: str) -> Path:
    """Reject in-repo grant paths that would not match the OAuth gitignore.

    The JSON grant and the derived ``.sqlite`` store (plus WAL/SHM sidecars from
    ``token_path.with_suffix('.sqlite')``) must stay out of git via
    ``**/google-oauth-*.json`` and ``**/google-oauth-*.sqlite*``.
    """
    resolved = path.expanduser().resolve()
    if not resolved.is_relative_to(_PROJECT_ROOT.resolve()):
        return path
    if not resolved.name.startswith("google-oauth-") or not resolved.name.endswith(
        ".json"
    ):
        raise ValueError(
            f"{env_name} must use a google-oauth-*.json filename so the grant "
            "and derived google-oauth-*.sqlite store stay gitignored"
        )
    sqlite_name = resolved.with_suffix(".sqlite").name
    if not sqlite_name.startswith("google-oauth-") or not sqlite_name.endswith(
        ".sqlite"
    ):
        raise ValueError(
            f"{env_name} must derive a google-oauth-*.sqlite filename so the "
            "SQLite grant stays gitignored"
        )
    return path


def _require_github_oauth_json_path(path: Path, env_name: str) -> Path:
    """Reject in-repo grant paths that would not match the OAuth gitignore."""
    resolved = path.expanduser().resolve()
    if not resolved.is_relative_to(_PROJECT_ROOT.resolve()):
        return path
    if not resolved.name.startswith("github-oauth-") or not resolved.name.endswith(
        ".json"
    ):
        raise ValueError(
            f"{env_name} must use a github-oauth-*.json filename so the grant "
            "and derived github-oauth-*.sqlite store stay gitignored"
        )
    sqlite_name = resolved.with_suffix(".sqlite").name
    if not sqlite_name.startswith("github-oauth-") or not sqlite_name.endswith(
        ".sqlite"
    ):
        raise ValueError(
            f"{env_name} must derive a github-oauth-*.sqlite filename so the "
            "SQLite grant stays gitignored"
        )
    return path


def _require_jira_dc_json_path(path: Path, env_name: str) -> Path:
    """Reject in-repo state paths that would not match the Data Center gitignore."""
    resolved = path.expanduser().resolve()
    if not resolved.is_relative_to(_PROJECT_ROOT.resolve()):
        return path
    if not resolved.name.startswith("jira-dc-") or not resolved.name.endswith(".json"):
        raise ValueError(
            f"{env_name} must use a jira-dc-*.json filename so the state stays gitignored"
        )
    return path


def _require_jira_oauth_json_path(path: Path, env_name: str) -> Path:
    """Reject in-repo grant paths that would not match the OAuth gitignore."""
    resolved = path.expanduser().resolve()
    if not resolved.is_relative_to(_PROJECT_ROOT.resolve()):
        return path
    if not resolved.name.startswith("jira-oauth-") or not resolved.name.endswith(
        ".json"
    ):
        raise ValueError(
            f"{env_name} must use a jira-oauth-*.json filename so the grant stays gitignored"
        )
    return path


def _load_chroma_settings() -> ChromaSettings:
    collection = os.getenv("CHROMA_COLLECTION", "kernector_knowledge")
    if not collection.strip():
        raise ValueError(f"CHROMA_COLLECTION must be non-empty, got {collection!r}")
    persist_path = os.getenv("CHROMA_PERSIST_PATH", "data/chroma")
    if not persist_path.strip():
        raise ValueError(
            f"CHROMA_PERSIST_PATH must be non-empty, got {persist_path!r}"
        )
    return ChromaSettings(
        persist_path=_resolve_under_project_root(persist_path),
        collection=collection,
    )


def _load_knowledge_settings() -> KnowledgeSettings:
    corpus_path = os.getenv(
        "KNOWLEDGE_CORPUS_PATH", "data/knowledge/documents.json"
    )
    if not corpus_path.strip():
        raise ValueError(
            f"KNOWLEDGE_CORPUS_PATH must be non-empty, got {corpus_path!r}"
        )
    return KnowledgeSettings(
        corpus_path=_resolve_under_project_root(corpus_path),
    )


def _optional_env(name: str, default: str | None = None) -> str | None:
    """Return a stripped env value, or ``None`` when absent or blank.

    Args:
        name: Environment variable name.
        default: Fallback when the variable is unset. Blank values still
            resolve to ``None`` (they do not fall through to ``default``).
    """
    raw = os.getenv(name, default)
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def _load_document_catalog_settings() -> DocumentCatalogSettings:
    raw_sql = _optional_env(
        "DOCUMENT_CATALOG_SQL_PATH", "data/catalog/catalog.sqlite"
    )
    # Blank is stored as None — validated at catalog build so HTTP bootstrap
    # and OpenAPI export stay catalog-agnostic.
    return DocumentCatalogSettings(
        sql_path=_resolve_under_project_root(raw_sql) if raw_sql else None,
        workspace_id=_optional_env("DOCUMENT_CATALOG_WORKSPACE_ID"),
    )


def _load_upload_blob_settings() -> UploadBlobSettings:
    root = os.getenv("DOCUMENT_UPLOAD_BLOB_PATH", "data/uploads")
    if not root.strip():
        raise ValueError(
            f"DOCUMENT_UPLOAD_BLOB_PATH must be non-empty, got {root!r}"
        )
    return UploadBlobSettings(root=_resolve_under_project_root(root))


def _env_bool(name: str, default: str) -> bool:
    raw = os.getenv(name, default)
    if raw is None:
        raise ValueError(f"{name} must be a boolean, got {raw!r}")
    normalized = str(raw).strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be a boolean, got {raw!r}")


def _load_retrieval_settings() -> RetrievalSettings:
    limit = _env_int("RETRIEVAL_LIMIT", "5")
    if limit <= 0:
        raise ValueError(f"RETRIEVAL_LIMIT must be > 0, got {limit}")
    raw_threshold = os.getenv("RELEVANCE_THRESHOLD", "0.0")
    try:
        threshold = float(raw_threshold)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"RELEVANCE_THRESHOLD must be a number, got {raw_threshold!r}"
        ) from exc
    if not -1.0 <= threshold <= 1.0:
        raise ValueError(
            f"RELEVANCE_THRESHOLD must be within [-1.0, 1.0], got {threshold}"
        )
    hybrid_enabled = _env_bool("HYBRID_SEARCH_ENABLED", "false")
    raw_alpha = os.getenv("HYBRID_ALPHA", "0.5")
    try:
        hybrid_alpha = float(raw_alpha)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"HYBRID_ALPHA must be a number, got {raw_alpha!r}"
        ) from exc
    if not 0.0 <= hybrid_alpha <= 1.0:
        raise ValueError(
            f"HYBRID_ALPHA must be within [0.0, 1.0], got {hybrid_alpha}"
        )
    return RetrievalSettings(
        limit=limit,
        relevance_threshold=threshold,
        hybrid_enabled=hybrid_enabled,
        hybrid_alpha=hybrid_alpha,
    )


def _load_prompt_settings() -> PromptSettings:
    raw = os.getenv("PROMPT_PACKS", "")
    names = _csv(raw)
    default_key_raw = os.getenv("PROMPT_DEFAULT_KEY")
    default_key: str | None
    if default_key_raw is None:
        default_key = None
    elif not default_key_raw.strip():
        raise ValueError(
            f"PROMPT_DEFAULT_KEY must be non-empty, got {default_key_raw!r}"
        )
    else:
        default_key = default_key_raw.strip()
    return PromptSettings(
        pack_paths=tuple(
            _PROJECT_ROOT / "prompts" / "packs" / name for name in names
        ),
        default_key=default_key,
    )


def _load_domain_tool_settings() -> DomainToolSettings:
    raw = os.getenv("DOMAIN_TOOL_PACKS", "")
    names = _csv(raw)
    seen: set[str] = set()
    ordered: list[str] = []
    for name in names:
        if name in seen:
            raise ValueError(
                f"DOMAIN_TOOL_PACKS contains duplicate pack id: {name!r}"
            )
        seen.add(name)
        ordered.append(name)
    return DomainToolSettings(
        enabled_packs=tuple(ordered),
        agent_loop=_env_bool("SOFTWARE_DELIVERY_AGENT_LOOP", "false"),
    )


def _env_truthy(name: str, default: str = "") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def require_admin_api_token_from_env() -> str:
    """Return the interim Admin API bearer; fail closed when unset.

    Protects ``/api/v1/admin/*`` management endpoints (#324). Distinct from
    MCP access-profile tokens. Never log or persist this value.
    """
    load_dotenv(override=False)
    token = (os.getenv("ADMIN_API_TOKEN") or "").strip()
    if not token:
        raise ValueError("ADMIN_API_TOKEN is required and must be non-blank")
    return token


def require_mcp_settings_from_env() -> McpSettings:
    """Parse and validate MCP transport settings; fail closed on invalid hosts.

    Caller authentication uses per-profile bearer tokens (#324), not a shared
    ``MCP_AUTH_TOKEN``. Called only when building the MCP app — not from
    :func:`load_settings`.
    """
    load_dotenv(override=False)
    hosts = _csv(os.getenv("MCP_ALLOWED_HOSTS", ""))
    if not hosts:
        raise ValueError(
            "MCP_ALLOWED_HOSTS is required and must include at least one host"
        )
    seen_hosts: set[str] = set()
    for host in hosts:
        if not host.strip():
            raise ValueError("MCP_ALLOWED_HOSTS must not contain blank entries")
        if "*" in host:
            raise ValueError(
                "MCP_ALLOWED_HOSTS must not include wildcards; list exact hosts"
            )
        if host in seen_hosts:
            raise ValueError(f"MCP_ALLOWED_HOSTS contains duplicate host: {host!r}")
        seen_hosts.add(host)
    origins = _csv(os.getenv("MCP_ALLOWED_ORIGINS", ""))
    seen_origins: set[str] = set()
    for origin in origins:
        if not origin.strip():
            raise ValueError("MCP_ALLOWED_ORIGINS must not contain blank entries")
        if "*" in origin:
            raise ValueError(
                "MCP_ALLOWED_ORIGINS must not include wildcards; list exact origins"
            )
        if origin in seen_origins:
            raise ValueError(
                f"MCP_ALLOWED_ORIGINS contains duplicate origin: {origin!r}"
            )
        seen_origins.add(origin)
    return McpSettings(
        allowed_hosts=hosts,
        allowed_origins=origins,
    )


def _load_auth_settings() -> AuthSettings:
    """Parse local auth env vars (#182)."""
    raw_path = os.getenv("AUTH_SQL_PATH", "data/auth/auth.sqlite")
    sql_path = _resolve_under_project_root(raw_path)
    session_ttl = _env_int("AUTH_SESSION_TTL_SECONDS", str(60 * 60 * 24 * 7))
    if session_ttl <= 0:
        raise ValueError(f"AUTH_SESSION_TTL_SECONDS must be > 0, got {session_ttl}")
    csrf_raw = os.getenv("AUTH_CSRF_KEY", "dev-only-change-me-auth-csrf-key!!")
    if len(csrf_raw.encode("utf-8")) < 16:
        raise ValueError("AUTH_CSRF_KEY must be at least 16 bytes")
    trusted = _csv(os.getenv("AUTH_TRUSTED_ORIGINS", "http://localhost:3000"))
    if not trusted:
        raise ValueError("AUTH_TRUSTED_ORIGINS must list at least one origin")
    if "*" in trusted:
        raise ValueError("AUTH_TRUSTED_ORIGINS must not include '*'")
    max_failures = _env_int("AUTH_LOGIN_MAX_FAILURES", "5")
    if max_failures <= 0:
        raise ValueError(f"AUTH_LOGIN_MAX_FAILURES must be > 0, got {max_failures}")
    lockout = _env_int("AUTH_LOGIN_LOCKOUT_SECONDS", "900")
    if lockout <= 0:
        raise ValueError(f"AUTH_LOGIN_LOCKOUT_SECONDS must be > 0, got {lockout}")
    bootstrap_raw = os.getenv("AUTH_WORKSPACE_BOOTSTRAP", "").strip().lower()
    workspace_bootstrap = bootstrap_raw in {"1", "true", "yes", "on"}
    # Cookie name is fixed so the Next middleware/BFF stay in sync (ADR 0013).
    return AuthSettings(
        sql_path=sql_path,
        session_ttl_seconds=session_ttl,
        csrf_key=csrf_raw.encode("utf-8"),
        trusted_origins=trusted,
        login_max_failures=max_failures,
        login_lockout_seconds=lockout,
        cookie_name="kernector_session",
        workspace_bootstrap=workspace_bootstrap,
    )


def _load_http_adapter_settings() -> HttpAdapterSettings:
    """Parse HTTP adapter CORS flags (after ``load_dotenv``).

    ``HTTP_CORS_ORIGINS`` must not include ``*`` — that would be a permissive
    production default. Rejection lives here (not only in the HTTP adapter) so
    the CLI and any future non-HTTP adapter also refuse to start with that
    misconfiguration:
    ``*`` in shared Settings is never a safe process-wide default. When
    ``HTTP_DEV_CORS`` is off, origins are ignored at the adapter but the
    ``*`` check still runs at load time.
    """
    origins = _csv(os.getenv("HTTP_CORS_ORIGINS", "http://localhost:3000"))
    if "*" in origins:
        raise ValueError(
            "HTTP_CORS_ORIGINS must not include '*'; list explicit origins"
        )
    return HttpAdapterSettings(
        dev_cors=_env_truthy("HTTP_DEV_CORS"),
        cors_origins=origins,
    )


def _load_google_drive_settings() -> GoogleDriveSettings:
    """Parse optional Drive connector env vars without reading credential JSON."""
    raw_file = _optional_env("GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE")
    service_account_file = (
        _resolve_under_project_root(raw_file) if raw_file else None
    )
    # Charset checks run when the connector is built so HTTP/OpenAPI bootstrap
    # stays Drive-agnostic.
    folder_id = _optional_env("GOOGLE_DRIVE_FOLDER_ID")
    page_size = _env_int("GOOGLE_DRIVE_PAGE_SIZE", "100")
    if not 1 <= page_size <= 1000:
        raise ValueError(
            f"GOOGLE_DRIVE_PAGE_SIZE must satisfy 1 <= page_size <= 1000, "
            f"got {page_size}"
        )
    return GoogleDriveSettings(
        service_account_file=service_account_file,
        folder_id=folder_id,
        page_size=page_size,
    )


def _load_github_settings() -> GitHubSettings:
    """Parse optional GitHub connector env vars without persisting tokens."""
    max_file_bytes = _env_int("GITHUB_MAX_FILE_BYTES", str(512 * 1024))
    if max_file_bytes <= 0:
        raise ValueError(
            f"GITHUB_MAX_FILE_BYTES must be > 0, got {max_file_bytes}"
        )
    page_size = _env_int("GITHUB_PAGE_SIZE", "100")
    if not 1 <= page_size <= 100:
        raise ValueError(
            f"GITHUB_PAGE_SIZE must satisfy 1 <= page_size <= 100, got {page_size}"
        )
    project_number_raw = _optional_env("GITHUB_PROJECT_NUMBER")
    project_number = None
    if project_number_raw is not None:
        try:
            project_number = int(project_number_raw)
        except ValueError as exc:
            raise ValueError(
                f"GITHUB_PROJECT_NUMBER must be an integer, got {project_number_raw!r}"
            ) from exc
        if project_number <= 0:
            raise ValueError(
                f"GITHUB_PROJECT_NUMBER must be > 0, got {project_number}"
            )
    ref = _optional_env("GITHUB_REF", "HEAD") or "HEAD"
    max_repositories = _env_int("GITHUB_MAX_REPOSITORIES", "16")
    if max_repositories <= 0:
        raise ValueError(
            f"GITHUB_MAX_REPOSITORIES must be > 0, got {max_repositories}"
        )
    return GitHubSettings(
        token=_optional_env("GITHUB_TOKEN"),
        owner=_optional_env("GITHUB_OWNER"),
        repo=_optional_env("GITHUB_REPO"),
        ref=ref,
        include_paths=_csv(os.getenv("GITHUB_INCLUDE_PATHS", "")),
        exclude_paths=_csv(os.getenv("GITHUB_EXCLUDE_PATHS", "")),
        extensions=_csv(os.getenv("GITHUB_EXTENSIONS", ".md,.py,.txt")),
        max_file_bytes=max_file_bytes,
        max_repositories=max_repositories,
        project_owner=_optional_env("GITHUB_PROJECT_OWNER"),
        project_number=project_number,
        page_size=page_size,
        connector_id=_optional_env("GITHUB_CONNECTOR_ID"),
    )


def _load_rag_judge_settings() -> RagJudgeSettings:
    """Parse independent Judge env vars. Never default from LLM_PROVIDER."""
    provider_raw = os.getenv("RAG_JUDGE_PROVIDER")
    provider = provider_raw.strip().lower() if provider_raw and provider_raw.strip() else None
    model_raw = os.getenv("RAG_JUDGE_MODEL")
    model = model_raw.strip() if model_raw and model_raw.strip() else None
    base_raw = os.getenv("RAG_JUDGE_BASE_URL")
    base_url = base_raw.strip() if base_raw and base_raw.strip() else None
    seed_raw = os.getenv("RAG_JUDGE_SEED")
    seed: int | None
    if seed_raw is None or not seed_raw.strip():
        seed = None
    else:
        try:
            seed = int(seed_raw.strip())
        except ValueError as exc:
            raise ValueError(
                f"RAG_JUDGE_SEED must be an integer, got {seed_raw!r}"
            ) from exc
    if provider is not None and provider not in {"openrouter", "ollama"}:
        raise ValueError(
            f"RAG_JUDGE_PROVIDER must be openrouter or ollama, got {provider!r}"
        )
    return RagJudgeSettings(
        provider=provider,
        model=model,
        base_url=base_url,
        seed=seed,
    )


def _require_absolute_http_url(name: str, raw: str) -> str:
    """Reject relative paths and non-http(s) schemes for OAuth redirects."""
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{name} must be an absolute http(s) URL")
    return raw


def _load_google_oauth_settings() -> GoogleOAuthSettings:
    """Parse user-OAuth env without reading stored refresh tokens."""
    client_id = _optional_env("GOOGLE_OAUTH_CLIENT_ID")
    client_secret = _optional_env("GOOGLE_OAUTH_CLIENT_SECRET")
    raw_redirect = _optional_env("GOOGLE_OAUTH_REDIRECT_URI")
    raw_frontend = _optional_env("GOOGLE_OAUTH_FRONTEND_REDIRECT")
    raw_token = _optional_env("GOOGLE_OAUTH_TOKEN_PATH")
    raw_state = _optional_env("GOOGLE_OAUTH_STATE_PATH")
    ttl = _env_int("GOOGLE_OAUTH_STATE_TTL_SECONDS", "600")
    if ttl < 30:
        raise ValueError("GOOGLE_OAUTH_STATE_TTL_SECONDS must be at least 30")
    redirect_uri = (
        _require_absolute_http_url("GOOGLE_OAUTH_REDIRECT_URI", raw_redirect)
        if raw_redirect
        else None
    )
    frontend_redirect = (
        _require_absolute_http_url("GOOGLE_OAUTH_FRONTEND_REDIRECT", raw_frontend)
        if raw_frontend
        else None
    )
    token_path = _require_google_oauth_json_path(
        (
            _resolve_under_project_root(raw_token)
            if raw_token
            else _PROJECT_ROOT / "data" / "google-oauth-connection.json"
        ),
        "GOOGLE_OAUTH_TOKEN_PATH",
    )
    state_path = _require_google_oauth_json_path(
        (
            _resolve_under_project_root(raw_state)
            if raw_state
            else _PROJECT_ROOT / "data" / "google-oauth-state.json"
        ),
        "GOOGLE_OAUTH_STATE_PATH",
    )
    return GoogleOAuthSettings(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        frontend_redirect=frontend_redirect,
        token_path=token_path,
        state_path=state_path,
        state_ttl_seconds=ttl,
    )


def _load_github_oauth_settings() -> GitHubOAuthSettings:
    """Parse GitHub user-OAuth env without reading stored tokens."""
    import warnings

    client_id = _optional_env("GITHUB_OAUTH_CLIENT_ID")
    client_secret = _optional_env("GITHUB_OAUTH_CLIENT_SECRET")
    raw_redirect = _optional_env("GITHUB_OAUTH_REDIRECT_URI")
    raw_frontend = _optional_env("GITHUB_OAUTH_FRONTEND_REDIRECT")
    raw_token = _optional_env("GITHUB_OAUTH_TOKEN_PATH")
    raw_state = _optional_env("GITHUB_OAUTH_STATE_PATH")
    raw_legacy_workspace = _optional_env("GITHUB_OAUTH_LEGACY_IMPORT_WORKSPACE_ID")
    ttl = _env_int("GITHUB_OAUTH_STATE_TTL_SECONDS", "600")
    if ttl < 30:
        raise ValueError("GITHUB_OAUTH_STATE_TTL_SECONDS must be at least 30")
    if raw_state:
        warnings.warn(
            "GITHUB_OAUTH_STATE_PATH is deprecated; GitHub OAuth CSRF state is "
            "stored in the grant SQLite file derived from GITHUB_OAUTH_TOKEN_PATH. "
            "The env var is ignored for live state storage.",
            DeprecationWarning,
            stacklevel=2,
        )
    redirect_uri = (
        _require_absolute_http_url("GITHUB_OAUTH_REDIRECT_URI", raw_redirect)
        if raw_redirect
        else None
    )
    frontend_redirect = (
        _require_absolute_http_url("GITHUB_OAUTH_FRONTEND_REDIRECT", raw_frontend)
        if raw_frontend
        else None
    )
    token_path = _require_github_oauth_json_path(
        (
            _resolve_under_project_root(raw_token)
            if raw_token
            else _PROJECT_ROOT / "data" / "github-oauth-connection.json"
        ),
        "GITHUB_OAUTH_TOKEN_PATH",
    )
    state_path = _require_github_oauth_json_path(
        (
            _resolve_under_project_root(raw_state)
            if raw_state
            else _PROJECT_ROOT / "data" / "github-oauth-state.json"
        ),
        "GITHUB_OAUTH_STATE_PATH",
    )
    legacy_import_workspace_id = None
    if raw_legacy_workspace is not None:
        from infrastructure.catalog.workspace import parse_workspace_id

        legacy_import_workspace_id = parse_workspace_id(raw_legacy_workspace)
    return GitHubOAuthSettings(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        frontend_redirect=frontend_redirect,
        token_path=token_path,
        state_path=state_path,
        state_ttl_seconds=ttl,
        legacy_import_workspace_id=legacy_import_workspace_id,
    )


_JIRA_MAX_ISSUES_CEILING = 50_000


def _load_jira_settings() -> JiraSettings:
    """Parse Jira sync limits; the issue ceiling bounds one sync run."""
    page_size = _env_int("JIRA_PAGE_SIZE", "100")
    if not 1 <= page_size <= 100:
        raise ValueError(
            f"JIRA_PAGE_SIZE must satisfy 1 <= page_size <= 100, got {page_size}"
        )
    max_issues = _env_int("JIRA_MAX_ISSUES", "5000")
    if not 1 <= max_issues <= _JIRA_MAX_ISSUES_CEILING:
        raise ValueError(
            "JIRA_MAX_ISSUES must satisfy "
            f"1 <= max_issues <= {_JIRA_MAX_ISSUES_CEILING}, got {max_issues}"
        )
    return JiraSettings(
        include_comments=_env_bool("JIRA_INCLUDE_COMMENTS", "false"),
        page_size=page_size,
        max_issues=max_issues,
        acceptance_criteria_field=_optional_jira_custom_field(
            "JIRA_ACCEPTANCE_CRITERIA_FIELD"
        ),
    )


def _load_jira_oauth_settings() -> JiraOAuthSettings:
    """Parse Atlassian 3LO env without reading stored tokens."""
    raw_redirect = _optional_env("JIRA_OAUTH_REDIRECT_URI")
    raw_frontend = _optional_env("JIRA_OAUTH_FRONTEND_REDIRECT")
    raw_token = _optional_env("JIRA_OAUTH_TOKEN_PATH")
    raw_state = _optional_env("JIRA_OAUTH_STATE_PATH")
    ttl = _env_int("JIRA_OAUTH_STATE_TTL_SECONDS", "600")
    if ttl < 30:
        raise ValueError("JIRA_OAUTH_STATE_TTL_SECONDS must be at least 30")
    return JiraOAuthSettings(
        client_id=_optional_env("JIRA_OAUTH_CLIENT_ID"),
        client_secret=_optional_env("JIRA_OAUTH_CLIENT_SECRET"),
        redirect_uri=(
            _require_absolute_http_url("JIRA_OAUTH_REDIRECT_URI", raw_redirect)
            if raw_redirect
            else None
        ),
        frontend_redirect=(
            _require_absolute_http_url("JIRA_OAUTH_FRONTEND_REDIRECT", raw_frontend)
            if raw_frontend
            else None
        ),
        token_path=_require_jira_oauth_json_path(
            (
                _resolve_under_project_root(raw_token)
                if raw_token
                else _PROJECT_ROOT / "data" / "jira-oauth-connection.json"
            ),
            "JIRA_OAUTH_TOKEN_PATH",
        ),
        state_path=_require_jira_oauth_json_path(
            (
                _resolve_under_project_root(raw_state)
                if raw_state
                else _PROJECT_ROOT / "data" / "jira-oauth-state.json"
            ),
            "JIRA_OAUTH_STATE_PATH",
        ),
        state_ttl_seconds=ttl,
    )

def _load_jira_data_center_oauth_settings() -> JiraDataCenterOAuthSettings | None:
    """Parse all-or-none ``JIRA_DC_OAUTH_*`` into nested Hub OAuth settings."""
    client_id = _optional_env("JIRA_DC_OAUTH_CLIENT_ID")
    client_secret = _optional_env("JIRA_DC_OAUTH_CLIENT_SECRET")
    raw_redirect = _optional_env("JIRA_DC_OAUTH_REDIRECT_URI")
    present = tuple(
        name
        for name, value in (
            ("JIRA_DC_OAUTH_CLIENT_ID", client_id),
            ("JIRA_DC_OAUTH_CLIENT_SECRET", client_secret),
            ("JIRA_DC_OAUTH_REDIRECT_URI", raw_redirect),
        )
        if value is not None
    )
    if not present:
        return None
    if len(present) != 3:
        missing = (
            {"JIRA_DC_OAUTH_CLIENT_ID", "JIRA_DC_OAUTH_CLIENT_SECRET", "JIRA_DC_OAUTH_REDIRECT_URI"}
            - set(present)
        )
        raise ValueError(
            "JIRA_DC_OAUTH_CLIENT_ID, JIRA_DC_OAUTH_CLIENT_SECRET, and "
            "JIRA_DC_OAUTH_REDIRECT_URI must be set together; missing "
            + ", ".join(sorted(missing))
        )
    assert client_id is not None and client_secret is not None and raw_redirect is not None
    return JiraDataCenterOAuthSettings(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=_require_absolute_http_url("JIRA_DC_OAUTH_REDIRECT_URI", raw_redirect),
    )


def _load_jira_data_center_settings(
    *,
    acceptance_criteria_field: str | None = None,
) -> JiraDataCenterSettings | None:
    """Parse Data Center env; base URL, token, or complete DC OAuth activates mode.

    ``JIRA_DC_TOKEN`` remains the optional #346 service-account fallback and may
    sit beside Hub OAuth. Cloud ``JIRA_OAUTH_*`` vs DC exclusivity is enforced in
    ``load_settings`` as a v1 deployment constraint, not a permanent domain
    invariant. ``JIRA_DC_ACCEPTANCE_CRITERIA_FIELD`` is parsed by the caller so
    Hub-routed Test Design keeps it when env DC mode is off (#568).
    """
    raw_base_url = _optional_env("JIRA_DC_BASE_URL")
    token = _optional_env("JIRA_DC_TOKEN")
    oauth = _load_jira_data_center_oauth_settings()
    allow_http = _env_bool("JIRA_DC_ALLOW_HTTP", "false")
    raw_state = _optional_env("JIRA_DC_STATE_PATH")
    state_path = _require_jira_dc_json_path(
        (
            _resolve_under_project_root(raw_state)
            if raw_state
            else _PROJECT_ROOT / "data" / "jira-dc-connection.json"
        ),
        "JIRA_DC_STATE_PATH",
    )
    if oauth is not None and raw_base_url is None:
        raise ValueError(
            "JIRA_DC_BASE_URL is required when JIRA_DC_OAUTH_CLIENT_ID, "
            "JIRA_DC_OAUTH_CLIENT_SECRET, or JIRA_DC_OAUTH_REDIRECT_URI is set"
        )
    if raw_base_url is None and token is None and oauth is None:
        return None
    return JiraDataCenterSettings(
        base_url=(
            _require_jira_dc_base_url(raw_base_url, allow_http=allow_http)
            if raw_base_url
            else None
        ),
        token=token,
        allow_http=allow_http,
        state_path=state_path,
        acceptance_criteria_field=acceptance_criteria_field,
        oauth=oauth,
    )


_XRAY_DEPLOYMENTS = frozenset({"cloud", "server"})
_JIRA_PROJECT_KEY = re.compile(r"[A-Z][A-Z0-9_]*")


def _load_xray_settings() -> XraySettings:
    """Parse ``XRAY_*``; an unset ``XRAY_DEPLOYMENT`` keeps Xray disabled."""
    shared = {**_load_xray_test_file_tags(), **_load_xray_test_creation()}
    raw_deployment = _optional_env("XRAY_DEPLOYMENT")
    if raw_deployment is None:
        return replace(XraySettings(), **shared)
    return replace(_load_xray_deployment(raw_deployment), **shared)


def _load_xray_test_creation() -> dict[str, object]:
    """Parse the file-based test creation settings (#397)."""
    raw_types = _optional_env("XRAY_STORY_ISSUE_TYPES")
    story_issue_types = XraySettings().story_issue_types
    if raw_types is not None:
        story_issue_types = tuple(item.strip() for item in raw_types.split(","))
        folded = [item.casefold() for item in story_issue_types]
        if not all(story_issue_types) or len(set(folded)) != len(folded):
            raise ValueError(
                "XRAY_STORY_ISSUE_TYPES must be a comma-separated list of non-empty, "
                "distinct issue type names or ids"
            )
    link_direction = os.getenv("XRAY_LINK_DIRECTION", "outward").strip().casefold()
    if link_direction not in {"outward", "inward"}:
        raise ValueError("XRAY_LINK_DIRECTION must be 'outward' or 'inward'")
    template = os.getenv(
        "XRAY_NEW_FILE_NAME_TEMPLATE", "{epic_summary}__{story_summary}"
    ).strip()
    if not template:
        raise ValueError("XRAY_NEW_FILE_NAME_TEMPLATE must be a non-empty template")
    allowed = {"{epic_key}", "{epic_summary}", "{story_key}", "{story_summary}"}
    placeholders = set(re.findall(r"\{[a-z_]+\}", template))
    if placeholders - allowed:
        raise ValueError(
            "XRAY_NEW_FILE_NAME_TEMPLATE may only use {epic_key}, {epic_summary}, "
            "{story_key} and {story_summary}"
        )
    return {
        "default_component": _optional_env("XRAY_DEFAULT_COMPONENT"),
        "story_issue_types": story_issue_types,
        "link_direction": link_direction,
        "new_file_name_template": template,
    }


_XRAY_TAG_FORBIDDEN = frozenset("@:=|,")
_XRAY_TAG_ISSUE_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]*-[0-9]+")


def _load_xray_test_file_tags() -> dict[str, object]:
    """Parse the test file tag names (#396); blank values keep the defaults."""
    defaults = XraySettings()
    test_tag = _xray_tag_name("XRAY_TEST_TAG", _optional_env("XRAY_TEST_TAG") or defaults.test_tag)
    story_tag = _xray_tag_name(
        "XRAY_STORY_TAG", _optional_env("XRAY_STORY_TAG") or defaults.story_tag
    )
    if story_tag.casefold() == test_tag.casefold():
        raise ValueError("XRAY_STORY_TAG must differ from XRAY_TEST_TAG (case-insensitive)")
    raw_manual = _optional_env("XRAY_MANUAL_TAGS")
    manual_tags = (
        defaults.manual_tags
        if raw_manual is None
        else tuple(_xray_tag_name("XRAY_MANUAL_TAGS", item) for item in raw_manual.split(","))
    )
    folded = [tag.casefold() for tag in manual_tags]
    if len(set(folded)) != len(folded):
        raise ValueError("XRAY_MANUAL_TAGS must not repeat a tag (case-insensitive)")
    if {test_tag.casefold(), story_tag.casefold()} & set(folded):
        raise ValueError(
            "XRAY_MANUAL_TAGS must not reuse XRAY_TEST_TAG or XRAY_STORY_TAG (case-insensitive)"
        )
    return {"test_tag": test_tag, "story_tag": story_tag, "manual_tags": manual_tags}


def _xray_tag_name(env_name: str, raw: str) -> str:
    value = raw.strip()
    if (
        not value
        or any(char.isspace() or char in _XRAY_TAG_FORBIDDEN for char in value)
        or _XRAY_TAG_ISSUE_KEY.fullmatch(value) is not None
    ):
        raise ValueError(
            f"{env_name} entries must be single non-empty tags without whitespace, "
            "'@', ':', '=', '|' or ',' and must not look like an issue key"
        )
    return value


def _load_xray_deployment(raw_deployment: str) -> XraySettings:
    deployment = raw_deployment.strip().lower()
    if deployment not in _XRAY_DEPLOYMENTS:
        raise ValueError("XRAY_DEPLOYMENT must be 'cloud' or 'server'")
    project_key = _optional_env("XRAY_PROJECT_KEY")
    if project_key is None:
        raise ValueError("XRAY_PROJECT_KEY is required when XRAY_DEPLOYMENT is set")
    project_key = project_key.strip()
    if _JIRA_PROJECT_KEY.fullmatch(project_key) is None:
        raise ValueError("XRAY_PROJECT_KEY must be a Jira project key such as QA")
    link_type = os.getenv("XRAY_LINK_TYPE", "Test").strip()
    if deployment == "server":
        # Server/DC credentials come from Hub workspace config + vault at
        # runtime (#569); process JIRA_DC_* is not required to enable Xray.
        return XraySettings(deployment=deployment, project_key=project_key, link_type=link_type)
    client_id = _optional_env("XRAY_CLIENT_ID")
    client_secret = _optional_env("XRAY_CLIENT_SECRET")
    if client_id is None:
        raise ValueError("XRAY_CLIENT_ID is required when XRAY_DEPLOYMENT=cloud")
    if client_secret is None:
        raise ValueError("XRAY_CLIENT_SECRET is required when XRAY_DEPLOYMENT=cloud")
    jira_cloud_id = _optional_env("XRAY_JIRA_CLOUD_ID")
    if jira_cloud_id is None:
        raise ValueError(
            "XRAY_JIRA_CLOUD_ID is required when XRAY_DEPLOYMENT=cloud "
            "(Atlassian cloudId the Xray API key was issued for)"
        )
    jira_cloud_id = jira_cloud_id.strip()
    if not jira_cloud_id:
        raise ValueError("XRAY_JIRA_CLOUD_ID must be a non-empty Atlassian cloudId")
    raw_base_url = _optional_env("XRAY_CLOUD_BASE_URL")
    return XraySettings(
        deployment=deployment,
        project_key=project_key,
        link_type=link_type,
        client_id=client_id,
        client_secret=client_secret,
        jira_cloud_id=jira_cloud_id,
        cloud_base_url=(
            _require_xray_cloud_base_url(raw_base_url)
            if raw_base_url
            else XraySettings().cloud_base_url
        ),
    )


def _require_xray_cloud_base_url(raw: str) -> str:
    parsed = urlparse(raw)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or "?" in raw
        or "#" in raw
    ):
        raise ValueError(
            "XRAY_CLOUD_BASE_URL must be an absolute https URL without credentials, "
            "query, or fragment"
        )
    return raw.rstrip("/")


_JIRA_CUSTOM_FIELD = re.compile(r"customfield_\d+")


def _optional_jira_custom_field(env_name: str) -> str | None:
    """Accept only ``customfield_<digits>`` so the id is safe in a ``fields`` query."""
    raw = _optional_env(env_name)
    if raw is None:
        return None
    if _JIRA_CUSTOM_FIELD.fullmatch(raw) is None:
        raise ValueError(f"{env_name} must look like customfield_<digits>")
    return raw


def _require_jira_dc_base_url(raw: str, *, allow_http: bool) -> str:
    """Accept ``https://host[:port][/context]``; ``http`` only when explicitly allowed."""
    parsed = urlparse(raw)
    schemes = {"https", "http"} if allow_http else {"https"}
    if (
        parsed.scheme not in schemes
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or "?" in raw
        or "#" in raw
    ):
        allowed = "an absolute https URL" + (" (or http)" if allow_http else "")
        raise ValueError(
            f"JIRA_DC_BASE_URL must be {allowed} without credentials, query, or fragment"
        )
    return raw.rstrip("/")
