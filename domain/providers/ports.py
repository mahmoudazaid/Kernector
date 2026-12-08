"""Ports for workspace AI credential vault and purpose profiles (#461/#463).

Deployment-scoped ports for #520 are parallel and do not replace historical
workspace ports.
"""

from __future__ import annotations

from typing import Mapping, Protocol, Sequence

from domain.providers.capabilities import Purpose
from domain.providers.credentials import DeploymentCredential, WorkspaceCredential
from domain.providers.profiles import ProfileStatus, WorkspaceAiProfile
from domain.providers.promotion import (
    PromoteDeploymentAiResult,
    PromotionSettingsDefaults,
)
from domain.providers.system_ai import SystemAiConfiguration, SystemAiSettingsView
from domain.providers.catalog_policy import CatalogReconcilePolicy
from domain.providers.model_capabilities import (
    CapabilityStatus,
    CatalogRefreshHealth,
    ModelAvailability,
    ProviderModelDescriptor,
)
from domain.providers.system_ai_providers import (
    ConnectionRefreshFingerprint,
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
)


class CredentialStore(Protocol):
    """Workspace-bound credential persistence (metadata + encrypted writes)."""

    def insert_active(
        self,
        *,
        credential_id: str,
        provider: str,
        plaintext_secret: str,
        key_hint: str,
        created_by: str,
    ) -> WorkspaceCredential:
        """Insert an active credential; encrypts *plaintext_secret* at rest."""
        ...

    def replace_active_secret(
        self, provider: str, plaintext_secret: str, *, key_hint: str
    ) -> WorkspaceCredential:
        """Overwrite the active secret without setting ``rotated_at``."""
        ...

    def rotate_active_secret(
        self, provider: str, plaintext_secret: str, *, key_hint: str
    ) -> WorkspaceCredential:
        """Overwrite the active secret and set ``rotated_at``."""
        ...

    def disable_active(self, provider: str) -> WorkspaceCredential:
        """Transition the active credential to disabled."""
        ...

    def revoke_active(self, provider: str) -> WorkspaceCredential:
        """Transition the active credential to revoked."""
        ...

    def get_active(self, provider: str) -> WorkspaceCredential | None:
        """Return metadata for the active credential for *provider*, if any."""
        ...

    def get(self, credential_id: str) -> WorkspaceCredential | None:
        """Return metadata for *credential_id* in this workspace, if any."""
        ...

    def list(self) -> tuple[WorkspaceCredential, ...]:
        """Return all credential metadata rows for this workspace."""
        ...


class CredentialSecretReveal(Protocol):
    """Narrow decrypt boundary for provider-call materialization (#464).

    Reveal is bound to an exact credential id so profile rows cannot pick up a
    rotated active-by-provider secret during materialization.
    """

    def reveal_credential(
        self, credential_id: str, *, expected_provider: str
    ) -> str:
        """Return plaintext for *credential_id* after workspace/provider/active checks."""
        ...


class ProfileStore(Protocol):
    """Workspace-bound non-secret AI purpose profile persistence (#463)."""

    def upsert(
        self,
        *,
        profile_id: str,
        purpose: Purpose,
        provider: str,
        model_id: str,
        base_url: str | None,
        credential_id: str | None,
        parameters: Mapping[str, object],
        status: ProfileStatus,
    ) -> WorkspaceAiProfile:
        """Insert or update the single profile for *purpose* in this workspace.

        When a row already exists for the purpose, ``profile_id`` and
        ``created_at`` are preserved; only mutable fields are updated.
        """
        ...

    def get(self, purpose: Purpose) -> WorkspaceAiProfile | None:
        """Return the profile for *purpose*, if any."""
        ...

    def get_by_id(self, profile_id: str) -> WorkspaceAiProfile | None:
        """Return metadata for *profile_id* in this workspace, if any."""
        ...

    def list(self) -> tuple[WorkspaceAiProfile, ...]:
        """Return all purpose profiles for this workspace."""
        ...

    def disable(self, purpose: Purpose) -> WorkspaceAiProfile:
        """Transition the profile for *purpose* to disabled."""
        ...


class DeploymentCredentialStore(Protocol):
    """Deployment-bound credential persistence (metadata + encrypted writes) (#520)."""

    def insert_active(
        self,
        *,
        credential_id: str,
        provider: str,
        plaintext_secret: str,
        key_hint: str,
        created_by: str,
    ) -> DeploymentCredential:
        """Insert an active credential; encrypts *plaintext_secret* at rest."""
        ...

    def replace_active_secret(
        self, provider: str, plaintext_secret: str, *, key_hint: str
    ) -> DeploymentCredential:
        """Overwrite the active secret without setting ``rotated_at``."""
        ...

    def rotate_active_secret(
        self, provider: str, plaintext_secret: str, *, key_hint: str
    ) -> DeploymentCredential:
        """Overwrite the active secret and set ``rotated_at``."""
        ...

    def disable_active(self, provider: str) -> DeploymentCredential:
        """Transition the active credential to disabled."""
        ...

    def revoke_active(self, provider: str) -> DeploymentCredential:
        """Transition the active credential to revoked."""
        ...

    def get_active(self, provider: str) -> DeploymentCredential | None:
        """Return metadata for the active credential for *provider*, if any."""
        ...

    def get(self, credential_id: str) -> DeploymentCredential | None:
        """Return metadata for *credential_id*, if any."""
        ...

    def list(self) -> tuple[DeploymentCredential, ...]:
        """Return all deployment credential metadata rows."""
        ...


class DeploymentCredentialSecretReveal(Protocol):
    """Narrow decrypt boundary for deployment credentials (#520)."""

    def reveal_credential(
        self, credential_id: str, *, expected_provider: str
    ) -> str:
        """Return plaintext for an active deployment credential id."""
        ...


class SystemAiConfigurationStore(Protocol):
    """Singleton non-secret System AI configuration persistence (#520)."""

    def get(self) -> SystemAiConfiguration | None:
        """Return the deployment configuration, if any."""
        ...

    def upsert(
        self,
        *,
        primary_provider: str,
        provider_base_url: str | None,
        credential_id: str | None,
        default_chat_model: str,
        allowed_chat_models: Sequence[str],
        embedding_model: str,
        provider_timeout: float,
        ollama_base_url: str | None,
        ollama_default_model: str | None,
        ollama_timeout: float | None,
        ollama_probe_timeout: float | None,
    ) -> SystemAiConfiguration:
        """Insert or replace the singleton configuration row."""
        ...


class DeploymentAiPromotionRepository(Protocol):
    """Private transactional seam: one connection under BEGIN IMMEDIATE (#520)."""

    def promote(
        self,
        *,
        from_workspace: str | None,
        defaults: PromotionSettingsDefaults,
    ) -> PromoteDeploymentAiResult:
        """Run atomic promotion; raise PromoteDeploymentAiError on failure."""
        ...


class SystemAiSettingsRepository(Protocol):
    """Atomic System AI Settings read/write under one SQLite transaction (#465)."""

    def get_view(self) -> SystemAiSettingsView:
        """Return the singleton safe settings view (configured or not)."""
        ...

    def save(
        self,
        *,
        primary_provider: str,
        provider_base_url: str | None,
        default_chat_model: str,
        allowed_chat_models: Sequence[str],
        embedding_model: str,
        provider_timeout: float,
        ollama_base_url: str | None,
        ollama_default_model: str | None,
        ollama_timeout: float | None,
        ollama_probe_timeout: float | None,
        openrouter_api_key: str | None,
        actor_user_id: str,
    ) -> SystemAiSettingsView:
        """Create/rotate OpenRouter credential and upsert config atomically."""
        ...


class ProviderModelCatalog(Protocol):
    """Provider-agnostic catalog port returning normalized model descriptors (#533).

    Callers supply base URL and a transient plaintext credential. The port must
    never persist credentials or include them in descriptors, results,
    exceptions, logs, or ``repr`` output.
    """

    def fetch_snapshot(
        self,
        *,
        provider_id: str,
        base_url: str,
        api_key: str | None,
    ) -> Sequence[ProviderModelDescriptor]:
        """Return a complete normalized snapshot or raise a typed failure."""
        ...


class SystemAiProvidersRepository(Protocol):
    """Deployment provider connections, model allowlists, and AI defaults (#527)."""

    def list_provider_cards(self) -> tuple[ProviderCardView, ...]:
        """Return metadata-only provider cards (no secrets)."""
        ...

    def get_provider_card(self, provider: str) -> ProviderCardView | None:
        """Return one provider card, if present."""
        ...

    def upsert_openrouter(
        self,
        *,
        base_url: str | None,
        request_timeout: float,
        api_key: str | None,
        actor_user_id: str,
        display_name: str | None = None,
    ) -> ProviderCardView:
        """Create or update the OpenRouter connection as active."""
        ...

    def upsert_ollama(
        self,
        *,
        base_url: str | None,
        request_timeout: float,
        probe_timeout: float | None,
        display_name: str | None = None,
    ) -> ProviderCardView:
        """Create or update the Ollama connection as active."""
        ...

    def enable_provider(self, provider: str) -> ProviderCardView:
        """Transition a disabled provider connection to active."""
        ...

    def disable_provider(self, provider: str) -> ProviderCardView:
        """Persist connection status disabled (blocked when used by defaults)."""
        ...

    def revoke_provider(self, provider: str) -> ProviderCardView:
        """Atomically persist connection status revoked (blocked when used by defaults)."""
        ...

    def rotate_provider_key(
        self, provider: str, *, api_key: str, actor_user_id: str
    ) -> ProviderCardView:
        """Rotate the active-by-provider vault secret for OpenRouter."""
        ...

    def list_models(self, provider: str) -> tuple[ProviderModelView, ...]:
        """Return allowlisted models for a provider (metadata only)."""
        ...

    def ensure_model_row(
        self,
        provider: str,
        model_id: str,
        *,
        enabled: bool = True,
        supports_chat: bool = False,
        supports_embedding: bool = False,
        capability_status: CapabilityStatus = "unverified",
        availability: ModelAvailability = "available",
        capability_source: str | None = None,
        verified_at: str | None = None,
    ) -> ProviderModelView:
        """Insert a model row if missing; never overwrite existing evidence.

        Migration-only seam (#466). Single production caller:
        ``MigrateEnvAiToDeployment``.
        """
        ...

    def reveal_active_secret(self, provider: str) -> str | None:
        """Return the active plaintext secret for rediscovery probes, or None."""
        ...

    def set_model_enabled(
        self, provider: str, model_id: str, *, enabled: bool
    ) -> ProviderModelView:
        """Enable or disable a model (disable blocked when used by defaults)."""
        ...

    def remove_model(self, provider: str, model_id: str) -> None:
        """Remove a model (blocked when used by defaults)."""
        ...

    def get_defaults(self) -> SystemAiDefaults:
        """Return Chat/Embedding defaults as (provider, model) pairs."""
        ...

    def save_defaults(
        self,
        *,
        chat_provider: str | None,
        chat_model: str | None,
        embedding_provider: str | None,
        embedding_model: str | None,
        judge_update: tuple[str | None, str | None] | None = None,
    ) -> SystemAiDefaults:
        """Validate and persist defaults; reject without mutating prior row.

        ``judge_update`` is None to preserve prior judge values, ``(None, None)``
        to clear, or ``(provider, model)`` to set a validated pair.
        """
        ...

    def get_connection_fingerprint(
        self, provider_id: str
    ) -> ConnectionRefreshFingerprint | None:
        """Return connection identity used to reject stale catalog applies."""
        ...

    def apply_catalog_refresh(
        self,
        *,
        provider_id: str,
        snapshot: Sequence[ProviderModelDescriptor],
        verified_at: str,
        expected: ConnectionRefreshFingerprint,
        policy: CatalogReconcilePolicy,
    ) -> SystemAiDefaults:
        """Atomically upsert a complete snapshot using *policy* knobs."""
        ...

    def mark_catalog_refresh_health(
        self,
        provider_id: str,
        *,
        health: CatalogRefreshHealth,
        attempted_at: str,
    ) -> ProviderCardView:
        """Update provider refresh health without mutating model evidence."""
        ...

    def list_eligible_default_models(
        self, provider_id: str, *, purpose: str
    ) -> tuple[ProviderModelView, ...]:
        """Return models eligible for AI Defaults for *purpose*."""
        ...
