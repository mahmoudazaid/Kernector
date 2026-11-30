"""Workspace-bound vault/profile store factories for AI Settings (#465)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from application.errors import ConfigurationError
from application.providers.credential_summary import (
    GetCurrentCredentialSummary,
    ListCurrentCredentialSummaries,
)
from application.providers.credential_test import TestWorkspaceCredential
from application.providers.credentials import (
    CreateWorkspaceCredential,
    DisableWorkspaceCredential,
    RevokeWorkspaceCredential,
    RotateWorkspaceCredential,
)
from application.providers.profile_queries import (
    DisableWorkspaceAiProfile,
    ListWorkspaceAiProfiles,
)
from application.providers.profiles import ActivateWorkspaceAiProfile
from composition.container import load_runtime_settings
from composition.providers.integration_registry import (
    build_provider_settings_integration_registry,
)
from infrastructure.config import Settings
from infrastructure.providers.secret_crypto import (
    SecretCryptoError,
    secret_crypto_from_vault_settings,
)
from infrastructure.providers.sql_profiles import SqlProfileStore
from infrastructure.providers.sql_reveal import SqlCredentialSecretReveal
from infrastructure.providers.sql_store import SqlCredentialStore

__all__ = [
    "WorkspaceAiSettingsBundle",
    "build_workspace_ai_settings",
    "clear_workspace_ai_settings_cache",
]


@dataclass(frozen=True, slots=True)
class WorkspaceAiSettingsBundle:
    """Use cases bound to one trusted workspace (no cross-workspace reuse)."""

    workspace_id: str
    create_credential: CreateWorkspaceCredential
    rotate_credential: RotateWorkspaceCredential
    disable_credential: DisableWorkspaceCredential
    revoke_credential: RevokeWorkspaceCredential
    list_credential_summaries: ListCurrentCredentialSummaries
    get_credential_summary: GetCurrentCredentialSummary
    test_credential: TestWorkspaceCredential
    activate_profile: ActivateWorkspaceAiProfile
    list_profiles: ListWorkspaceAiProfiles
    disable_profile: DisableWorkspaceAiProfile


def build_workspace_ai_settings(
    settings: Settings | None = None,
    *,
    workspace_id: str,
) -> WorkspaceAiSettingsBundle:
    """Build vault-backed AI Settings use cases for *workspace_id*.

    Raises:
        ConfigurationError: Vault master key missing/invalid (fail closed).
    """
    resolved = settings if settings is not None else load_runtime_settings()
    try:
        crypto = secret_crypto_from_vault_settings(
            resolved.credential_vault.master_key,
            resolved.credential_vault.key_version,
        )
    except SecretCryptoError as error:
        raise ConfigurationError("credential vault is unavailable") from error

    catalog_path = Path(resolved.document_catalog.sql_path)
    store = SqlCredentialStore(catalog_path, workspace_id, crypto=crypto)
    reveal = SqlCredentialSecretReveal(catalog_path, workspace_id, crypto=crypto)
    profiles = SqlProfileStore(catalog_path, workspace_id)
    registry = build_provider_settings_integration_registry()

    # Probe is resolved per call via a thin adapter so registry updates apply.
    class _RegistryProbe:
        def probe(self, provider: str, plaintext_secret: str):
            return registry.probe_for(provider).probe(provider, plaintext_secret)

    return WorkspaceAiSettingsBundle(
        workspace_id=workspace_id,
        create_credential=CreateWorkspaceCredential(store=store),
        rotate_credential=RotateWorkspaceCredential(store=store),
        disable_credential=DisableWorkspaceCredential(store=store),
        revoke_credential=RevokeWorkspaceCredential(store=store),
        list_credential_summaries=ListCurrentCredentialSummaries(store=store),
        get_credential_summary=GetCurrentCredentialSummary(store=store),
        test_credential=TestWorkspaceCredential(
            store=store, reveal=reveal, probe=_RegistryProbe()
        ),
        activate_profile=ActivateWorkspaceAiProfile(
            profile_store=profiles, credential_store=store
        ),
        list_profiles=ListWorkspaceAiProfiles(store=profiles),
        disable_profile=DisableWorkspaceAiProfile(store=profiles),
    )


@lru_cache(maxsize=32)
def _cached_bundle(workspace_id: str, settings_id: int) -> WorkspaceAiSettingsBundle:
    # settings_id breaks cache when tests reload settings; never share across
    # workspaces (cache key includes workspace_id).
    return build_workspace_ai_settings(workspace_id=workspace_id)


def clear_workspace_ai_settings_cache() -> None:
    """Drop cached workspace AI Settings bundles (tests)."""
    _cached_bundle.cache_clear()
