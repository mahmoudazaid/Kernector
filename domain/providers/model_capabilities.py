"""Model-level capability resolution for System AI allowlists (#465).

Capabilities are derived from provider metadata catalogs/adapters — never from
client-supplied flags or vendor prefixes in the model id.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Mapping

CapabilityStatus = Literal["verified", "unverified"]

# OpenRouter embeddings eligibility comes from its embeddings-model catalog.
# Vendor prefixes alone never imply embedding fitness.
_OPENROUTER_EMBEDDING_MODELS: frozenset[str] = frozenset(
    {
        "openai/text-embedding-3-small",
        "openai/text-embedding-3-large",
        "openai/text-embedding-ada-002",
        "qwen/qwen3-embedding-8b",
        "qwen/qwen3-embedding-4b",
        "google/gemini-embedding-001",
        "google/text-embedding-004",
        "thenlper/gte-large",
        "thenlper/gte-base",
        "intfloat/e5-large-v2",
        "intfloat/e5-base-v2",
        "nomic-ai/nomic-embed-text-v1.5",
        "nomic-ai/nomic-embed-text-v1",
    }
)

# Chat routing namespaces OpenRouter exposes. Membership never implies embeddings.
_OPENROUTER_CHAT_NAMESPACES: frozenset[str] = frozenset(
    {
        "openai",
        "anthropic",
        "google",
        "meta-llama",
        "mistralai",
        "qwen",
        "deepseek",
        "cohere",
        "perplexity",
        "x-ai",
    }
)


@dataclass(frozen=True, slots=True)
class ResolvedModelCapabilities:
    supports_chat: bool
    supports_embedding: bool
    capability_status: CapabilityStatus


def is_openrouter_embedding_model(model_id: str) -> bool:
    return model_id.strip() in _OPENROUTER_EMBEDDING_MODELS


def resolve_model_capabilities(
    provider: str,
    model_id: str,
    *,
    discovery: Mapping[str, bool] | None = None,
) -> ResolvedModelCapabilities:
    """Resolve verified/unverified chat and embedding fitness for a model.

    ``discovery`` is optional provider-adapter metadata (e.g. Ollama tags).
    When discovery is absent and the model is not in a known catalog, the
    result is unverified and never embedding-selectable.
    """
    mid = model_id.strip()
    known = provider.strip()

    if known == "openrouter":
        if is_openrouter_embedding_model(mid):
            return ResolvedModelCapabilities(
                supports_chat=False,
                supports_embedding=True,
                capability_status="verified",
            )
        namespace = mid.split("/", 1)[0] if "/" in mid else ""
        if namespace in _OPENROUTER_CHAT_NAMESPACES:
            # Namespace membership is never used to infer embeddings.
            return ResolvedModelCapabilities(
                supports_chat=True,
                supports_embedding=False,
                capability_status="verified",
            )
        return ResolvedModelCapabilities(
            supports_chat=False,
            supports_embedding=False,
            capability_status="unverified",
        )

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

    _ = known  # future direct providers supply their own adapters
    return ResolvedModelCapabilities(
        supports_chat=False,
        supports_embedding=False,
        capability_status="unverified",
    )


def openrouter_embedding_catalog() -> frozenset[str]:
    return _OPENROUTER_EMBEDDING_MODELS
