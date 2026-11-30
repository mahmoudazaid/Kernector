"""Materialize EmbeddingModel from a resolved workspace AI profile (#464)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from application.errors import ConfigurationError, MissingProviderCredentialsError
from application.providers.profiles import ResolveWorkspaceAiProfile
from domain.ports import EmbeddingModel
from domain.providers.errors import (
    CredentialNotFoundError,
    CredentialVaultError,
    ProfileCredentialError,
    ProfileNotFoundError,
)
from domain.providers.gating import require_provider_purpose
from domain.providers.ports import (
    CredentialSecretReveal,
    CredentialStore,
    ProfileStore,
)
from domain.providers.profiles import ResolvedAiProfile, is_credentialless_provider
from infrastructure.config import OpenRouterSettings
from infrastructure.embeddings.openrouter import (
    EmbeddingConfigError,
    OpenRouterEmbeddings,
)
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_profiles import SqlProfileStore
from infrastructure.providers.sql_reveal import SqlCredentialSecretReveal
from infrastructure.providers.sql_store import SqlCredentialStore


class _EmbeddingClient(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def resolve_embedding_model_for_workspace(
    settings: Any,
    *,
    workspace_id: str,
    provider: str | None = None,
) -> EmbeddingModel:
    """Resolve embedding via workspace AI profile, with transitional env fallback."""
    from composition.container import build_embedding_model

    def _env_fallback() -> EmbeddingModel:
        return build_embedding_model(settings, provider=provider)

    try:
        catalog_path = _require_catalog_path(settings)
        crypto = _crypto_from_settings(settings)
    except ConfigurationError:
        return _env_fallback()

    try:
        return build_workspace_embedding_model(
            settings,
            workspace_id=workspace_id,
            profile_store=SqlProfileStore(catalog_path, workspace_id),
            credential_store=SqlCredentialStore(
                catalog_path, workspace_id, crypto=crypto
            ),
            reveal=SqlCredentialSecretReveal(
                catalog_path, workspace_id, crypto=crypto
            ),
        )
    except ProfileNotFoundError:
        return _env_fallback()


def build_workspace_embedding_model_from_settings(
    settings: Any,
    *,
    workspace_id: str,
    client: _EmbeddingClient | None = None,
) -> EmbeddingModel:
    """Bind SQL profile/vault adapters to *workspace_id* and materialize embeddings."""
    catalog_path = _require_catalog_path(settings)
    crypto = _crypto_from_settings(settings)
    return build_workspace_embedding_model(
        settings,
        workspace_id=workspace_id,
        profile_store=SqlProfileStore(catalog_path, workspace_id),
        credential_store=SqlCredentialStore(
            catalog_path, workspace_id, crypto=crypto
        ),
        reveal=SqlCredentialSecretReveal(
            catalog_path, workspace_id, crypto=crypto
        ),
        client=client,
    )


def build_workspace_embedding_model(
    settings: Any,
    *,
    workspace_id: str,
    profile_store: ProfileStore,
    credential_store: CredentialStore,
    reveal: CredentialSecretReveal,
    client: _EmbeddingClient | None = None,
) -> EmbeddingModel:
    """Resolve the workspace embedding profile, then materialize an EmbeddingModel."""
    resolver = ResolveWorkspaceAiProfile(
        profile_store=profile_store,
        credential_store=credential_store,
        workspace_id=workspace_id,
        env_fallback_enabled=bool(
            getattr(settings, "workspace_ai_env_fallback", False)
        ),
        env_fallback_workspace_id=getattr(
            settings, "workspace_ai_env_fallback_workspace_id", None
        ),
        env_fallback=None,
    )
    profile = resolver.execute("embedding")
    timeout = float(getattr(getattr(settings, "openrouter", None), "timeout", 30.0))
    return materialize_embedding_model(
        profile,
        reveal=reveal,
        timeout=timeout,
        client=client,
    )


def materialize_embedding_model(
    profile: ResolvedAiProfile,
    *,
    reveal: CredentialSecretReveal | None = None,
    timeout: float,
    client: _EmbeddingClient | None = None,
) -> EmbeddingModel:
    """Build an EmbeddingModel from a sanitized resolved profile."""
    if profile.purpose != "embedding":
        raise ProfileCredentialError("profile purpose mismatch")
    require_provider_purpose(profile.provider, "embedding")
    if profile.source == "sql":
        return _materialize_sql_embedding(
            profile, reveal=reveal, timeout=timeout, client=client
        )
    raise ProfileCredentialError("env embedding materialization is not wired")


def resolve_embedding_model_id_for_workspace(
    settings: Any,
    *,
    workspace_id: str,
) -> str:
    """Return the effective embedding model id for processing fingerprints (#380)."""
    resolver_settings_ok = True
    try:
        catalog_path = _require_catalog_path(settings)
        crypto = _crypto_from_settings(settings)
    except ConfigurationError:
        resolver_settings_ok = False
        catalog_path = None
        crypto = None

    if resolver_settings_ok:
        assert catalog_path is not None and crypto is not None
        try:
            profile = ResolveWorkspaceAiProfile(
                profile_store=SqlProfileStore(catalog_path, workspace_id),
                credential_store=SqlCredentialStore(
                    catalog_path, workspace_id, crypto=crypto
                ),
                workspace_id=workspace_id,
                env_fallback_enabled=bool(
                    getattr(settings, "workspace_ai_env_fallback", False)
                ),
                env_fallback_workspace_id=getattr(
                    settings, "workspace_ai_env_fallback_workspace_id", None
                ),
                env_fallback=None,
            ).execute("embedding")
            return profile.model_id
        except ProfileNotFoundError:
            pass

    embedding_model = getattr(
        getattr(settings, "openrouter", None), "embedding_model", ""
    )
    if not str(embedding_model).strip():
        raise ConfigurationError(
            "Missing OPENROUTER_EMBEDDING_MODEL. Add it to .env before embedding."
        )
    return str(embedding_model).strip()


def _materialize_sql_embedding(
    profile: ResolvedAiProfile,
    *,
    reveal: CredentialSecretReveal | None,
    timeout: float,
    client: _EmbeddingClient | None,
) -> EmbeddingModel:
    if is_credentialless_provider(profile.provider):
        raise ProfileCredentialError("credentialless embedding is not wired")
    if reveal is None:
        raise ProfileCredentialError("credential is required")
    try:
        api_key = reveal.reveal_active_secret(profile.provider)
    except CredentialNotFoundError as error:
        raise ProfileCredentialError("credential not found") from error
    except CredentialVaultError as error:
        raise ProfileCredentialError("credential is unavailable") from error
    if profile.provider == "openrouter":
        config = OpenRouterSettings(
            api_key=api_key,
            base_url=profile.base_url,
            model=None,
            models=(),
            embedding_model=profile.model_id,
            rewrite_model=None,
            timeout=timeout,
        )
        try:
            return OpenRouterEmbeddings(config, client=client)
        except EmbeddingConfigError as error:
            raise MissingProviderCredentialsError(str(error)) from error
    raise ProfileCredentialError("provider embedding materialization is not wired")


def _require_catalog_path(settings: Any) -> Path:
    catalog = getattr(settings, "document_catalog", None)
    path = getattr(catalog, "sql_path", None) if catalog is not None else None
    if path is None:
        raise ConfigurationError(
            "Document catalog SQL path is required for workspace AI profiles."
        )
    return Path(path)


def _crypto_from_settings(settings: Any) -> SecretCrypto:
    vault = getattr(settings, "credential_vault", None)
    master_key = getattr(vault, "master_key", None) if vault is not None else None
    key_version = getattr(vault, "key_version", None) if vault is not None else None
    if master_key is None or key_version is None:
        raise ConfigurationError(
            "Credential vault master key is required for workspace AI profiles."
        )
    return SecretCrypto(master_key=master_key, key_version=int(key_version))
