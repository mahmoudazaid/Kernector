"""Materialize ChatModel from a resolved workspace AI profile (#464)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from pathlib import Path

from application.errors import ConfigurationError, MissingProviderCredentialsError
from application.providers.profiles import ResolveWorkspaceAiProfile
from domain.ports import ChatModel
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
from infrastructure.llm.openrouter import ChatConfigError, OpenRouterChat
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_profiles import SqlProfileStore
from infrastructure.providers.sql_reveal import SqlCredentialSecretReveal
from infrastructure.providers.sql_store import SqlCredentialStore


class _ChatModelFactory(Protocol):
    def __call__(
        self, config: OpenRouterSettings, settings: Mapping[str, object]
    ) -> object: ...


def resolve_chat_model_for_workspace(
    settings: Any,
    *,
    workspace_id: str,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    purpose: str = "chat",
) -> ChatModel:
    """Resolve chat/judge via workspace AI profile, with transitional env fallback.

    SQL profile for *workspace_id* wins. ``ProfileNotFoundError`` falls back to
    the legacy ``build_chat_model`` env path until env materialization (#464)
    and bootstrap removal (#466) land. Missing catalog/vault config also falls
    back; credential/materialize failures do not.
    """
    from composition.container import build_chat_model

    def _env_fallback() -> ChatModel:
        return build_chat_model(
            settings, provider=provider, model=model, base_url=base_url
        )

    try:
        catalog_path = _require_catalog_path(settings)
        crypto = _crypto_from_settings(settings)
    except ConfigurationError:
        return _env_fallback()

    try:
        return build_workspace_chat_model(
            settings,
            workspace_id=workspace_id,
            profile_store=SqlProfileStore(catalog_path, workspace_id),
            credential_store=SqlCredentialStore(
                catalog_path, workspace_id, crypto=crypto
            ),
            reveal=SqlCredentialSecretReveal(
                catalog_path, workspace_id, crypto=crypto
            ),
            purpose=purpose,
        )
    except ProfileNotFoundError:
        return _env_fallback()


def build_workspace_chat_model_from_settings(
    settings: Any,
    *,
    workspace_id: str,
    model_factory: _ChatModelFactory | None = None,
    purpose: str = "chat",
) -> ChatModel:
    """Bind SQL profile/vault adapters to *workspace_id* and materialize chat."""
    catalog_path = _require_catalog_path(settings)
    crypto = _crypto_from_settings(settings)
    return build_workspace_chat_model(
        settings,
        workspace_id=workspace_id,
        profile_store=SqlProfileStore(catalog_path, workspace_id),
        credential_store=SqlCredentialStore(
            catalog_path, workspace_id, crypto=crypto
        ),
        reveal=SqlCredentialSecretReveal(
            catalog_path, workspace_id, crypto=crypto
        ),
        model_factory=model_factory,
        purpose=purpose,
    )

def build_workspace_chat_model(
    settings: Any,
    *,
    workspace_id: str,
    profile_store: ProfileStore,
    credential_store: CredentialStore,
    reveal: CredentialSecretReveal,
    model_factory: _ChatModelFactory | None = None,
    purpose: str = "chat",
) -> ChatModel:
    """Resolve a workspace chat/judge profile, then materialize a ChatModel."""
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
    profile = resolver.execute(purpose)
    timeout = float(getattr(getattr(settings, "openrouter", None), "timeout", 30.0))
    return materialize_chat_model(
        profile,
        reveal=reveal,
        timeout=timeout,
        model_factory=model_factory,
    )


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


def materialize_chat_model(
    profile: ResolvedAiProfile,
    *,
    reveal: CredentialSecretReveal | None = None,
    timeout: float,
    model_factory: _ChatModelFactory | None = None,
) -> ChatModel:
    """Build a ChatModel from a sanitized resolved profile.

    SQL-sourced profiles take secrets from *reveal* only. Env-sourced
    materialization is a follow-up slice.
    """
    if profile.purpose not in {"chat", "judge"}:
        raise ProfileCredentialError("profile purpose mismatch")
    require_provider_purpose(profile.provider, profile.purpose)
    if profile.source == "sql":
        return _materialize_sql_chat(
            profile, reveal=reveal, timeout=timeout, model_factory=model_factory
        )
    raise ProfileCredentialError("env chat materialization is not wired")


def _materialize_sql_chat(
    profile: ResolvedAiProfile,
    *,
    reveal: CredentialSecretReveal | None,
    timeout: float,
    model_factory: _ChatModelFactory | None,
) -> ChatModel:
    if is_credentialless_provider(profile.provider):
        raise ProfileCredentialError("ollama chat materialization is not wired")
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
            model=profile.model_id,
            models=(profile.model_id,),
            embedding_model="",
            rewrite_model=None,
            timeout=timeout,
        )
        try:
            return OpenRouterChat(config, model_factory=model_factory)
        except ChatConfigError as error:
            raise MissingProviderCredentialsError(str(error)) from error
    raise ProfileCredentialError("provider chat materialization is not wired")
