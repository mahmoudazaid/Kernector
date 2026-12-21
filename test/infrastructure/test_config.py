"""Chroma and knowledge-corpus configuration: defaults, path resolution, validation."""

from pathlib import Path

import pytest

from infrastructure.config import load_settings

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Clear settings env so defaults are testable.

    ``load_dotenv`` is stubbed in ``test/conftest.py``. This fixture only
    removes pinned catalog/chroma keys so ``load_settings`` sees defaults.
    """
    monkeypatch.delenv("CHROMA_PERSIST_PATH", raising=False)
    monkeypatch.delenv("CHROMA_COLLECTION", raising=False)
    monkeypatch.delenv("KNOWLEDGE_CORPUS_PATH", raising=False)
    monkeypatch.delenv("DOCUMENT_CATALOG_SQL_PATH", raising=False)
    monkeypatch.delenv("CONTRACT_CHANGE_SQL_PATH", raising=False)
    # Workspace pin and retired-key clears live in test/conftest.py.
    monkeypatch.delenv("DOCUMENT_UPLOAD_BLOB_PATH", raising=False)
    monkeypatch.delenv("PROMPT_PACKS", raising=False)
    monkeypatch.delenv("PROMPT_DEFAULT_KEY", raising=False)
    monkeypatch.delenv("MAX_UPLOAD_BYTES", raising=False)
    monkeypatch.delenv("DOMAIN_TOOL_PACKS", raising=False)
    monkeypatch.delenv("HYBRID_SEARCH_ENABLED", raising=False)
    monkeypatch.delenv("HYBRID_ALPHA", raising=False)
    monkeypatch.delenv("RETRIEVAL_LIMIT", raising=False)
    monkeypatch.delenv("RELEVANCE_THRESHOLD", raising=False)
    monkeypatch.delenv("HTTP_DEV_CORS", raising=False)
    monkeypatch.delenv("HTTP_CORS_ORIGINS", raising=False)
    monkeypatch.delenv("GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE", raising=False)
    monkeypatch.delenv("GOOGLE_DRIVE_FOLDER_ID", raising=False)
    monkeypatch.delenv("GOOGLE_DRIVE_PAGE_SIZE", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_REDIRECT_URI", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_FRONTEND_REDIRECT", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_TOKEN_PATH", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_STATE_PATH", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_STATE_TTL_SECONDS", raising=False)
    return monkeypatch


def test_chroma_defaults(env: pytest.MonkeyPatch) -> None:
    chroma = load_settings().chroma
    assert chroma.persist_path == PROJECT_ROOT / "data" / "chroma"
    assert chroma.collection == "kernector_knowledge"


def test_relative_path_resolves_against_the_repo_root_not_the_cwd(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env.chdir(tmp_path)  # a CWD-relative resolution would land here instead
    env.setenv("CHROMA_PERSIST_PATH", "data/chroma")
    assert load_settings().chroma.persist_path == PROJECT_ROOT / "data" / "chroma"


def test_absolute_path_is_preserved(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "vectors"
    env.setenv("CHROMA_PERSIST_PATH", str(target))
    assert load_settings().chroma.persist_path == target


def test_tilde_is_expanded(env: pytest.MonkeyPatch) -> None:
    env.setenv("CHROMA_PERSIST_PATH", "~/kernector-chroma")
    assert load_settings().chroma.persist_path == Path.home() / "kernector-chroma"


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_blank_collection_is_rejected(env: pytest.MonkeyPatch, raw: str) -> None:
    env.setenv("CHROMA_COLLECTION", raw)
    with pytest.raises(ValueError, match="CHROMA_COLLECTION"):
        load_settings()


def test_loading_settings_creates_no_directories(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Configuration loading must not touch the filesystem (§3)."""
    target = tmp_path / "not-yet-created"
    env.setenv("CHROMA_PERSIST_PATH", str(target))
    assert load_settings().chroma.persist_path == target
    assert not target.exists()


def test_knowledge_corpus_defaults(env: pytest.MonkeyPatch) -> None:
    knowledge = load_settings().knowledge
    assert (
        knowledge.corpus_path
        == PROJECT_ROOT / "data" / "knowledge" / "documents.json"
    )


def test_knowledge_relative_path_resolves_against_repo_root_not_cwd(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env.chdir(tmp_path)
    env.setenv("KNOWLEDGE_CORPUS_PATH", "data/knowledge/documents.json")
    assert (
        load_settings().knowledge.corpus_path
        == PROJECT_ROOT / "data" / "knowledge" / "documents.json"
    )


def test_knowledge_absolute_path_is_preserved(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "custom-corpus.json"
    env.setenv("KNOWLEDGE_CORPUS_PATH", str(target))
    assert load_settings().knowledge.corpus_path == target


def test_knowledge_tilde_is_expanded(env: pytest.MonkeyPatch) -> None:
    env.setenv("KNOWLEDGE_CORPUS_PATH", "~/kernector-corpus.json")
    assert (
        load_settings().knowledge.corpus_path
        == Path.home() / "kernector-corpus.json"
    )


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_blank_knowledge_corpus_path_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("KNOWLEDGE_CORPUS_PATH", raw)
    with pytest.raises(ValueError, match="KNOWLEDGE_CORPUS_PATH"):
        load_settings()


def test_document_catalog_defaults(env: pytest.MonkeyPatch) -> None:
    catalog = load_settings().document_catalog
    assert catalog.sql_path == PROJECT_ROOT / "data" / "catalog" / "catalog.sqlite"
    assert catalog.workspace_id == "test-workspace"
    assert not hasattr(catalog, "path")
    assert not hasattr(catalog, "backend")


def test_contract_change_sql_path_defaults(env: pytest.MonkeyPatch) -> None:
    assert load_settings().contract_change_sql_path == (
        PROJECT_ROOT / "data" / "contract_change" / "revisions.sqlite"
    )


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_blank_contract_change_sql_path_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("CONTRACT_CHANGE_SQL_PATH", raw)
    with pytest.raises(ValueError, match="CONTRACT_CHANGE_SQL_PATH"):
        load_settings()


def test_upload_blob_defaults(env: pytest.MonkeyPatch) -> None:
    blobs = load_settings().upload_blobs
    assert blobs.root == PROJECT_ROOT / "data" / "uploads"


def test_upload_blob_absolute_path_is_preserved(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "blobs"
    env.setenv("DOCUMENT_UPLOAD_BLOB_PATH", str(target))
    assert load_settings().upload_blobs.root == target


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_blank_upload_blob_path_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("DOCUMENT_UPLOAD_BLOB_PATH", raw)
    with pytest.raises(ValueError, match="DOCUMENT_UPLOAD_BLOB_PATH"):
        load_settings()


def test_loading_upload_blob_settings_creates_no_directories(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "upload-blobs-not-yet"
    env.setenv("DOCUMENT_UPLOAD_BLOB_PATH", str(target))
    assert load_settings().upload_blobs.root == target
    assert not target.exists()


def test_document_catalog_absolute_sql_path_is_preserved(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    catalog = load_settings().document_catalog
    assert catalog.sql_path == tmp_path / "catalog.sqlite"
    assert catalog.workspace_id == "test-workspace"


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_blank_document_catalog_sql_path_is_absent(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("DOCUMENT_CATALOG_SQL_PATH", raw)
    assert load_settings().document_catalog.sql_path is None


def test_absent_workspace_id_is_none(env: pytest.MonkeyPatch) -> None:
    env.delenv("DOCUMENT_CATALOG_WORKSPACE_ID", raising=False)
    assert load_settings().document_catalog.workspace_id is None


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_blank_workspace_id_is_absent(env: pytest.MonkeyPatch, raw: str) -> None:
    env.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", raw)
    assert load_settings().document_catalog.workspace_id is None


@pytest.mark.parametrize("raw", ["ws/id", "ws id", "ws.id", "ws@id"])
def test_malformed_workspace_id_is_stored_for_catalog_build(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    """Charset checks run at catalog build, not settings load."""
    env.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", raw)
    assert load_settings().document_catalog.workspace_id == raw


def test_oversized_workspace_id_is_stored_for_catalog_build(
    env: pytest.MonkeyPatch,
) -> None:
    raw = "w" * 65
    env.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", raw)
    assert load_settings().document_catalog.workspace_id == raw


def test_workspace_id_is_stripped(env: pytest.MonkeyPatch) -> None:
    env.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "  ws-trim  ")
    assert load_settings().document_catalog.workspace_id == "ws-trim"


def test_retired_catalog_env_does_not_fail_settings_load(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Retired keys are rejected when building the catalog, not at load."""
    env.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    env.setenv("DOCUMENT_CATALOG_BACKEND", "json")
    assert load_settings().document_catalog.sql_path == tmp_path / "catalog.sqlite"
    env.delenv("DOCUMENT_CATALOG_BACKEND", raising=False)
    env.setenv("DOCUMENT_CATALOG_PATH", str(tmp_path / "uploads.json"))
    assert load_settings().document_catalog.workspace_id == "test-workspace"


def test_prompt_packs_default_to_none(env: pytest.MonkeyPatch) -> None:
    assert load_settings().prompts.pack_paths == ()


def test_prompt_packs_resolves_csv_names_under_packs_root(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv("PROMPT_PACKS", "alpha, beta")
    assert load_settings().prompts.pack_paths == (
        PROJECT_ROOT / "prompts" / "packs" / "alpha",
        PROJECT_ROOT / "prompts" / "packs" / "beta",
    )


@pytest.mark.parametrize("raw", ["", "   ", ",", " , , "])
def test_prompt_packs_allows_empty_list(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("PROMPT_PACKS", raw)
    assert load_settings().prompts.pack_paths == ()


def test_retrieval_defaults(env: pytest.MonkeyPatch) -> None:
    retrieval = load_settings().retrieval
    assert retrieval.limit == 5
    assert retrieval.relevance_threshold == 0.0
    assert retrieval.hybrid_enabled is False
    assert retrieval.hybrid_alpha == 0.5


def test_retrieval_settings_are_read_from_env(env: pytest.MonkeyPatch) -> None:
    env.setenv("RETRIEVAL_LIMIT", "12")
    env.setenv("RELEVANCE_THRESHOLD", "0.35")
    env.setenv("HYBRID_SEARCH_ENABLED", "true")
    env.setenv("HYBRID_ALPHA", "0.75")
    retrieval = load_settings().retrieval
    assert retrieval.limit == 12
    assert retrieval.relevance_threshold == 0.35
    assert retrieval.hybrid_enabled is True
    assert retrieval.hybrid_alpha == 0.75


@pytest.mark.parametrize("raw", ["maybe", "2", "TRUEE"])
def test_invalid_hybrid_search_enabled_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("HYBRID_SEARCH_ENABLED", raw)
    with pytest.raises(ValueError, match="HYBRID_SEARCH_ENABLED must be a boolean"):
        load_settings()


@pytest.mark.parametrize("raw", ["-0.1", "1.1", "2"])
def test_out_of_range_hybrid_alpha_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("HYBRID_ALPHA", raw)
    with pytest.raises(ValueError, match="HYBRID_ALPHA must be within"):
        load_settings()


def test_non_numeric_hybrid_alpha_is_rejected(env: pytest.MonkeyPatch) -> None:
    env.setenv("HYBRID_ALPHA", "half")
    with pytest.raises(ValueError, match="HYBRID_ALPHA must be a number"):
        load_settings()


@pytest.mark.parametrize("raw", ["0", "-1"])
def test_non_positive_retrieval_limit_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("RETRIEVAL_LIMIT", raw)
    with pytest.raises(ValueError, match="RETRIEVAL_LIMIT must be > 0"):
        load_settings()


def test_non_integer_retrieval_limit_is_rejected(env: pytest.MonkeyPatch) -> None:
    env.setenv("RETRIEVAL_LIMIT", "many")
    with pytest.raises(ValueError, match="RETRIEVAL_LIMIT must be an integer"):
        load_settings()


@pytest.mark.parametrize("raw", ["0", "-1"])
def test_non_positive_max_input_length_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("MAX_INPUT_LENGTH", raw)
    with pytest.raises(ValueError, match="MAX_INPUT_LENGTH must be > 0"):
        load_settings()


def test_non_integer_max_input_length_is_rejected(env: pytest.MonkeyPatch) -> None:
    env.setenv("MAX_INPUT_LENGTH", "abc")
    with pytest.raises(ValueError, match="MAX_INPUT_LENGTH must be an integer"):
        load_settings()


def test_max_upload_bytes_default(env: pytest.MonkeyPatch) -> None:
    assert load_settings().max_upload_bytes == 5 * 1024 * 1024


def test_max_upload_bytes_is_read_from_env(env: pytest.MonkeyPatch) -> None:
    env.setenv("MAX_UPLOAD_BYTES", "1048576")
    assert load_settings().max_upload_bytes == 1_048_576


@pytest.mark.parametrize("raw", ["0", "-1"])
def test_non_positive_max_upload_bytes_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("MAX_UPLOAD_BYTES", raw)
    with pytest.raises(ValueError, match="MAX_UPLOAD_BYTES must be > 0"):
        load_settings()


def test_non_integer_max_upload_bytes_is_rejected(env: pytest.MonkeyPatch) -> None:
    env.setenv("MAX_UPLOAD_BYTES", "big")
    with pytest.raises(ValueError, match="MAX_UPLOAD_BYTES must be an integer"):
        load_settings()


@pytest.mark.parametrize("raw", ["1.01", "-1.01", "42"])
def test_out_of_range_relevance_threshold_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    """The threshold is a cosine similarity, so it shares the port's [-1, 1]
    range. A value outside it silently disables or blanks the evidence filter."""
    env.setenv("RELEVANCE_THRESHOLD", raw)
    with pytest.raises(ValueError, match=r"RELEVANCE_THRESHOLD must be within"):
        load_settings()


def test_non_numeric_relevance_threshold_is_rejected(env: pytest.MonkeyPatch) -> None:
    env.setenv("RELEVANCE_THRESHOLD", "close-enough")
    with pytest.raises(ValueError, match="RELEVANCE_THRESHOLD must be a number"):
        load_settings()


def test_prompt_default_key_unset_is_none(env: pytest.MonkeyPatch) -> None:
    assert load_settings().prompts.default_key is None


def test_prompt_default_key_is_read_from_env(env: pytest.MonkeyPatch) -> None:
    env.setenv("PROMPT_DEFAULT_KEY", "knowledge_qa")
    assert load_settings().prompts.default_key == "knowledge_qa"


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_blank_prompt_default_key_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("PROMPT_DEFAULT_KEY", raw)
    with pytest.raises(ValueError, match="PROMPT_DEFAULT_KEY"):
        load_settings()


def test_rewrite_model_uses_dedicated_env_when_set(env: pytest.MonkeyPatch) -> None:
    env.setenv("OPENROUTER_MODEL", "chat/model")
    env.setenv("OPENROUTER_REWRITE_MODEL", "rewrite/model")
    assert load_settings().openrouter.rewrite_model == "rewrite/model"


def test_rewrite_model_falls_back_to_openrouter_model(
    env: pytest.MonkeyPatch,
) -> None:
    env.delenv("OPENROUTER_REWRITE_MODEL", raising=False)
    env.setenv("OPENROUTER_MODEL", "chat/model")
    assert load_settings().openrouter.rewrite_model == "chat/model"


def test_rewrite_model_is_none_when_both_unset(env: pytest.MonkeyPatch) -> None:
    env.delenv("OPENROUTER_REWRITE_MODEL", raising=False)
    env.delenv("OPENROUTER_MODEL", raising=False)
    assert load_settings().openrouter.rewrite_model is None


def test_domain_tool_packs_default_empty(env: pytest.MonkeyPatch) -> None:
    assert load_settings().domain_tools.enabled_packs == ()


def test_domain_tool_packs_parses_csv(env: pytest.MonkeyPatch) -> None:
    env.setenv("DOMAIN_TOOL_PACKS", "software-delivery")
    assert load_settings().domain_tools.enabled_packs == ("software-delivery",)


def test_domain_tool_packs_rejects_duplicates(env: pytest.MonkeyPatch) -> None:
    env.setenv("DOMAIN_TOOL_PACKS", "software-delivery,software-delivery")
    with pytest.raises(ValueError, match="duplicate"):
        load_settings()


def test_software_delivery_agent_loop_defaults_false(env: pytest.MonkeyPatch) -> None:
    env.delenv("SOFTWARE_DELIVERY_AGENT_LOOP", raising=False)
    assert load_settings().domain_tools.agent_loop is False


def test_software_delivery_agent_loop_parses_true(env: pytest.MonkeyPatch) -> None:
    env.setenv("SOFTWARE_DELIVERY_AGENT_LOOP", "true")
    assert load_settings().domain_tools.agent_loop is True


def test_http_cors_origins_rejects_star(env: pytest.MonkeyPatch) -> None:
    """``*`` is rejected at Settings load — intentional CLI/non-HTTP blast radius.

    A wildcard CORS allowlist is never safe in shared process config. Keeping
    the check in ``load_settings`` (not only the HTTP adapter) ensures every
    entrypoint fails fast rather than silently starting with an unsafe ``.env``.
    """
    env.setenv("HTTP_DEV_CORS", "true")
    env.setenv("HTTP_CORS_ORIGINS", "*")
    with pytest.raises(ValueError, match="must not include"):
        load_settings()


def test_http_cors_star_rejection_blocks_composition_load(
    env: pytest.MonkeyPatch,
) -> None:
    """composition.load_runtime_settings wraps the same ValueError for all UIs."""
    from application.errors import ConfigurationError
    from composition import load_runtime_settings

    env.setenv("HTTP_CORS_ORIGINS", "*")
    with pytest.raises(ConfigurationError, match="must not include"):
        load_runtime_settings()


def test_google_drive_settings_default_to_absent(env: pytest.MonkeyPatch) -> None:
    drive = load_settings().google_drive
    assert drive.service_account_file is None
    assert drive.folder_id is None
    assert drive.page_size == 100


def test_google_drive_relative_credential_path_resolves_against_repo_root(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env.chdir(tmp_path)
    env.setenv("GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE", "secrets/drive.json")
    env.setenv("GOOGLE_DRIVE_FOLDER_ID", "folder-123")
    drive = load_settings().google_drive
    assert drive.service_account_file == PROJECT_ROOT / "secrets" / "drive.json"
    assert drive.folder_id == "folder-123"
    assert drive.page_size == 100


def test_google_drive_absolute_credential_path_is_preserved(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "sa.json"
    env.setenv("GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE", str(target))
    env.setenv("GOOGLE_DRIVE_FOLDER_ID", "folder-123")
    assert load_settings().google_drive.service_account_file == target


def test_google_drive_page_size_is_read_from_env(env: pytest.MonkeyPatch) -> None:
    env.setenv("GOOGLE_DRIVE_PAGE_SIZE", "250")
    assert load_settings().google_drive.page_size == 250


@pytest.mark.parametrize("raw", ["0", "1001", "-1"])
def test_google_drive_page_size_out_of_range_is_rejected(
    env: pytest.MonkeyPatch, raw: str
) -> None:
    env.setenv("GOOGLE_DRIVE_PAGE_SIZE", raw)
    with pytest.raises(ValueError, match="GOOGLE_DRIVE_PAGE_SIZE"):
        load_settings()


def test_google_drive_page_size_non_integer_is_rejected(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv("GOOGLE_DRIVE_PAGE_SIZE", "many")
    with pytest.raises(ValueError, match="GOOGLE_DRIVE_PAGE_SIZE"):
        load_settings()


def test_blank_google_drive_folder_id_is_absent(env: pytest.MonkeyPatch) -> None:
    env.setenv("GOOGLE_DRIVE_FOLDER_ID", "   ")
    assert load_settings().google_drive.folder_id is None


def test_google_drive_folder_id_stores_malformed_for_connector_build(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv("GOOGLE_DRIVE_FOLDER_ID", "x' in parents or '' = '")
    assert (
        load_settings().google_drive.folder_id == "x' in parents or '' = '"
    )


def test_google_drive_folder_id_stores_drive_url_for_connector_build(
    env: pytest.MonkeyPatch,
) -> None:
    raw = "https://drive.google.com/drive/folders/abc123"
    env.setenv("GOOGLE_DRIVE_FOLDER_ID", raw)
    assert load_settings().google_drive.folder_id == raw


def test_load_settings_does_not_read_credential_json(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secret = tmp_path / "sa.json"
    secret.write_text('{"private_key": "DRIVE-SECRET-TOKEN-LEAK"}', encoding="utf-8")
    env.setenv("GOOGLE_DRIVE_SERVICE_ACCOUNT_FILE", str(secret))
    settings = load_settings()
    dumped = str(settings)
    assert "DRIVE-SECRET-TOKEN-LEAK" not in dumped
    assert settings.google_drive.service_account_file == secret


def test_google_oauth_defaults_are_absent(env: pytest.MonkeyPatch) -> None:
    oauth = load_settings().google_oauth
    assert oauth.client_id is None
    assert oauth.client_secret is None
    assert oauth.redirect_uri is None
    assert oauth.token_path == PROJECT_ROOT / "data" / "google-oauth-connection.json"


def test_google_oauth_absolute_token_path_is_preserved(
    env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secret = tmp_path / "drive-token.json"
    env.setenv("GOOGLE_OAUTH_TOKEN_PATH", str(secret))
    oauth = load_settings().google_oauth
    assert oauth.token_path == secret


def test_google_oauth_in_repo_token_path_must_match_gitignore(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv("GOOGLE_OAUTH_TOKEN_PATH", "data/drive-token.json")
    with pytest.raises(ValueError, match="google-oauth-\\*\\.json"):
        load_settings()


def test_google_oauth_relative_parent_token_path_is_allowed(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv("GOOGLE_OAUTH_TOKEN_PATH", "../outside-token.json")
    oauth = load_settings().google_oauth
    assert oauth.token_path == PROJECT_ROOT / "../outside-token.json"


def test_google_oauth_token_path_that_resolves_into_repo_must_match_gitignore(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv(
        "GOOGLE_OAUTH_TOKEN_PATH",
        str(PROJECT_ROOT / ".." / PROJECT_ROOT.name / "data" / "drive-token.json"),
    )
    with pytest.raises(ValueError, match="google-oauth-\\*\\.json"):
        load_settings()


def test_google_oauth_valid_token_path_derives_gitignored_sqlite_store(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv(
        "GOOGLE_OAUTH_TOKEN_PATH",
        str(PROJECT_ROOT / "data" / "google-oauth-connection.json"),
    )
    oauth = load_settings().google_oauth
    sqlite = oauth.token_path.with_suffix(".sqlite")
    assert sqlite.name.startswith("google-oauth-")
    assert sqlite.name.endswith(".sqlite")
    ignore = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "**/google-oauth-*.sqlite*" in ignore


def test_google_oauth_redirect_must_be_absolute_http(env: pytest.MonkeyPatch) -> None:
    env.setenv("GOOGLE_OAUTH_REDIRECT_URI", "/oauth/callback")
    with pytest.raises(ValueError, match="GOOGLE_OAUTH_REDIRECT_URI"):
        load_settings()


def test_google_oauth_state_ttl_minimum(env: pytest.MonkeyPatch) -> None:
    env.setenv("GOOGLE_OAUTH_STATE_TTL_SECONDS", "10")
    with pytest.raises(ValueError, match="GOOGLE_OAUTH_STATE_TTL_SECONDS"):
        load_settings()


def test_load_settings_does_not_include_oauth_secret_in_repr(
    env: pytest.MonkeyPatch,
) -> None:
    env.setenv("GOOGLE_OAUTH_CLIENT_ID", "client.apps.googleusercontent.com")
    env.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "oauth-client-secret-leak")
    env.setenv(
        "GOOGLE_OAUTH_REDIRECT_URI",
        "http://127.0.0.1:8000/api/v1/connectors/google-drive/oauth/callback",
    )
    settings = load_settings()
    dumped = str(settings)
    assert settings.google_oauth.client_secret == "oauth-client-secret-leak"
    assert "oauth-client-secret-leak" not in dumped
