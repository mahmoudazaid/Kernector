"""Materialize QueryRewriter from a resolved workspace AI profile (#464)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from application.errors import ConfigurationError, MissingProviderCredentialsError
from application.providers.profiles import ResolveWorkspaceAiProfile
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
from infrastructure.llm.query_rewrite import (
    OpenRouterQueryRewriter,
    QueryRewriteConfigError,
)
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_profiles import SqlProfileStore
from infrastructure.providers.sql_reveal import SqlCredentialSecretReveal
from infrastructure.providers.sql_store import SqlCredentialStore


class _InvocableModel(Protocol):
    def invoke(self, messages: object, **kwargs: object) -> object: ...


def resolve_query_rewriter_for_workspace(
    settings: Any,
    *,
    workspace_id: str,
) -> OpenRouterQueryRewriter | object:
    """Resolve rewrite via workspace AI profile, with transitional env fallback."""
    from composition.container import _build_query_rewriter

    def _env_fallback() -> object:
        provider = getattr(settings, "provider", "openrouter")
        require_provider_purpose(provider, "rewrite")
        return _build_query_rewriter(settings, provider)

    try:
        catalog_path = _require_catalog_path(settings)
        crypto = _crypto_from_settings(settings)
    except ConfigurationError:
        return _env_fallback()

    try:
        return build_workspace_query_rewriter(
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


def build_workspace_query_rewriter(
    settings: Any,
    *,
    workspace_id: str,
    profile_store: ProfileStore,
    credential_store: CredentialStore,
    reveal: CredentialSecretReveal,
    model: _InvocableModel | None = None,
) -> OpenRouterQueryRewriter:
    """Resolve the workspace rewrite profile, then materialize a QueryRewriter."""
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
    profile = resolver.execute("rewrite")
    timeout = float(getattr(getattr(settings, "openrouter", None), "timeout", 30.0))
    return materialize_query_rewriter(
        profile,
        reveal=reveal,
        timeout=timeout,
        model=model,
    )


def materialize_query_rewriter(
    profile: ResolvedAiProfile,
    *,
    reveal: CredentialSecretReveal | None = None,
    timeout: float,
    model: _InvocableModel | None = None,
) -> OpenRouterQueryRewriter:
    """Build a QueryRewriter from a sanitized resolved profile."""
    if profile.purpose != "rewrite":
        raise ProfileCredentialError("profile purpose mismatch")
    require_provider_purpose(profile.provider, "rewrite")
    if profile.source != "sql":
        raise ProfileCredentialError("env rewrite materialization is not wired")
    if is_credentialless_provider(profile.provider):
        raise ProfileCredentialError("credentialless rewrite is not wired")
    if reveal is None:
        raise ProfileCredentialError("credential is required")
    try:
        api_key = reveal.reveal_active_secret(profile.provider)
    except CredentialNotFoundError as error:
        raise ProfileCredentialError("credential not found") from error
    except CredentialVaultError as error:
        raise ProfileCredentialError("credential is unavailable") from error
    if profile.provider != "openrouter":
        raise ProfileCredentialError("provider rewrite materialization is not wired")
    config = OpenRouterSettings(
        api_key=api_key,
        base_url=profile.base_url,
        model=profile.model_id,
        models=(profile.model_id,),
        embedding_model="",
        rewrite_model=profile.model_id,
        timeout=timeout,
    )
    try:
        return OpenRouterQueryRewriter(config, model=model)
    except QueryRewriteConfigError as error:
        raise MissingProviderCredentialsError(str(error)) from error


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
