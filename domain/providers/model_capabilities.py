"""Model-level capability types and legacy Ollama discovery helpers (#465/#533).

OpenRouter capability evidence comes from the ProviderModelCatalog adapter.
Do not infer OpenRouter capabilities from namespaces or local allowlists.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal, Mapping

CapabilityStatus = Literal["verified", "unverified"]
ModelAvailability = Literal["available", "unavailable"]
CatalogRefreshHealth = Literal["ok", "stale", "unavailable"]


class ModelCapability(StrEnum):
    """Normalized Kernector purposes attested by provider catalog evidence."""

    CHAT = "chat"
    EMBEDDING = "embedding"


def normalize_capability_source(raw: str) -> str:
    """Validate a namespaced or provider-neutral evidence source string.

    Core does not maintain a closed provider-specific source enum. Adapters
    supply values such as ``openrouter:models`` or ``catalog:legacy``.
    """
    if not isinstance(raw, str):
        raise ValueError("capability source is required")
    value = raw.strip()
    if not value:
        raise ValueError("capability source is required")
    return value


@dataclass(frozen=True, slots=True)
class ProviderModelDescriptor:
    """Normalized catalog evidence for one provider model (#533).

    Adapters omit ``verified_at``; the refresh application stamps it after a
    complete successful snapshot using an injected clock.
    """

    provider_id: str
    model_id: str
    display_name: str
    capabilities: frozenset[ModelCapability]
    capability_status: CapabilityStatus
    source: str
    verified_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "source", normalize_capability_source(self.source)
        )
        if self.capability_status == "unverified" and self.capabilities:
            raise ValueError(
                "unverified descriptors must not invent capabilities"
            )
        if self.capability_status not in ("verified", "unverified"):
            raise ValueError("capability_status must be verified or unverified")


@dataclass(frozen=True, slots=True)
class ResolvedModelCapabilities:
    supports_chat: bool
    supports_embedding: bool
    capability_status: CapabilityStatus


def resolve_model_capabilities(
    provider: str,
    model_id: str,
    *,
    discovery: Mapping[str, bool] | None = None,
) -> ResolvedModelCapabilities:
    """Legacy helper retained for Ollama discovery until its catalog adapter.

    OpenRouter and other providers must not use this for capability inference —
    they obtain evidence via ``ProviderModelCatalog`` refresh.
    """
    mid = model_id.strip()
    known = provider.strip()
    _ = mid

    if known == "ollama":
        if discovery is not None:
            supports_chat = bool(discovery.get("supports_chat", False))
            supports_embedding = bool(discovery.get("supports_embedding", False))
            if supports_chat or supports_embedding:
                return ResolvedModelCapabilities(
                    supports_chat=supports_chat,
                    supports_embedding=supports_embedding,
                    capability_status="verified",
                )
        return ResolvedModelCapabilities(
            supports_chat=False,
            supports_embedding=False,
            capability_status="unverified",
        )

    return ResolvedModelCapabilities(
        supports_chat=False,
        supports_embedding=False,
        capability_status="unverified",
    )
