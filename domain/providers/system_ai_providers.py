"""Provider-first System AI domain models (#465 UX + #527/#533 registry)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from domain.providers.model_capabilities import (
    CapabilityStatus,
    CatalogRefreshHealth,
    ModelAvailability,
)

# Connection-creation UX remains limited to these providers in v1.
SystemAiV1ProviderId = Literal["openrouter", "ollama"]
ProviderConnectionStatus = Literal["active", "disabled", "revoked"]
ProviderCardStatus = Literal[
    "active",
    "disabled",
    "revoked",
    "connection_test_unavailable",
]
OpenRouterCredentialLifecycle = Literal["missing", "active", "disabled", "revoked"]

SYSTEM_AI_V1_CONNECTABLE_PROVIDERS: tuple[SystemAiV1ProviderId, ...] = (
    "openrouter",
    "ollama",
)

# Catalog/default persistence uses normalized provider_id strings validated
# against registered provider definitions and existing connection rows.
ProviderId = str

DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_PROVIDER_TIMEOUT = 60.0
DEFAULT_OLLAMA_PROBE_TIMEOUT = 5.0


@dataclass(frozen=True, slots=True)
class ProviderConnection:
    provider: ProviderId
    display_name: str
    base_url: str | None
    request_timeout: float
    probe_timeout: float | None
    status: ProviderConnectionStatus
    created_at: str
    updated_at: str
    catalog_refresh_health: CatalogRefreshHealth | None = None
    catalog_refresh_attempted_at: str | None = None
    catalog_refresh_succeeded_at: str | None = None
    active_credential_id: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderModel:
    provider: ProviderId
    model_id: str
    display_name: str | None
    supports_chat: bool
    supports_embedding: bool
    capability_status: CapabilityStatus
    enabled: bool
    created_at: str
    updated_at: str
    availability: ModelAvailability = "available"
    capability_source: str | None = None
    verified_at: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderCardView:
    provider: ProviderId
    display_name: str
    status: ProviderCardStatus
    base_url: str | None
    request_timeout: float
    probe_timeout: float | None
    credential_key_hint: str | None
    credential_status: OpenRouterCredentialLifecycle | None
    available_model_count: int
    allowed_model_count: int
    supports_embeddings: bool
    catalog_refresh_health: CatalogRefreshHealth | None = None
    catalog_refresh_attempted_at: str | None = None
    catalog_refresh_succeeded_at: str | None = None
    active_credential_id: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderModelView:
    provider: ProviderId
    model_id: str
    display_name: str
    via_label: str
    supports_chat: bool
    supports_embedding: bool
    capability_status: CapabilityStatus
    enabled: bool
    updated_at: str
    availability: ModelAvailability = "available"
    capability_source: str | None = None
    verified_at: str | None = None


@dataclass(frozen=True, slots=True)
class SystemAiDefaults:
    chat_provider: ProviderId | None
    chat_model: str | None
    embedding_provider: ProviderId | None
    embedding_model: str | None
    judge_provider: ProviderId | None = None
    judge_model: str | None = None
    rewrite_note: str = "Uses the Chat provider and model in v1"
    judge_note: str = (
        "Optional deployment default Judge. Workflows that request the judge "
        "purpose use this Settings selection; rubric and scoring stay with each "
        "workflow owner."
    )
    embedding_reindex_note: str = (
        "Changing the embedding model can require reindexing all Workspaces."
    )
    configuration_requires_attention: bool = False


@dataclass(frozen=True, slots=True)
class ConnectionRefreshFingerprint:
    """Identity used to reject stale catalog applies after concurrent changes."""

    provider_id: str
    status: str
    base_url: str | None
    active_credential_id: str | None
    active_credential_key_hint: str | None = None
    active_credential_updated_at: str | None = None


def display_name_for(provider: str) -> str:
    known = {
        "openrouter": "OpenRouter",
        "ollama": "Ollama",
        "openai": "OpenAI",
        "anthropic": "Anthropic",
        "gemini": "Gemini",
    }
    return known.get(provider, provider)


def via_label_for(provider: str) -> str:
    return f"via {display_name_for(provider)}"


def normalize_model_id(raw: str) -> str:
    value = raw.strip() if isinstance(raw, str) else ""
    if not value:
        raise ValueError("model_id is required")
    return value


def humanize_model_id(model_id: str) -> str:
    leaf = model_id.rsplit("/", 1)[-1]
    return leaf.replace("-", " ").replace("_", " ").strip() or model_id
