"""Canonical non-secret embedding identity for #380 fingerprints (#464)."""

from __future__ import annotations

import json

from domain.knowledge import ProcessingProfile
from domain.providers.errors import ProfileActivationError
from domain.providers.profiles import ResolvedAiProfile
from domain.providers.system_ai_providers import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OPENROUTER_BASE_URL,
)

__all__ = [
    "canonical_embedding_identity",
    "equivalent_embedding_model_identities",
    "equivalent_processing_fingerprints",
    "processing_embedding_model_field",
]

# Env bootstrap often leaves base_url unset (None) while SQL connections store
# the provider default URL. Vectors are identical; treat both as equivalent.
_DEFAULT_BASE_URL_BY_PROVIDER: dict[str, str] = {
    "openrouter": DEFAULT_OPENROUTER_BASE_URL,
    "ollama": DEFAULT_OLLAMA_BASE_URL,
}


def canonical_embedding_identity(profile: ResolvedAiProfile) -> str:
    """Return the full non-secret embedding identity JSON.

    Includes provider, model id, base URL, and vector-affecting parameters.
    Excludes credential id/secret so key rotation does not force reindex.

    Byte-compatible with ``main``: the profile's ``base_url`` is stored as-is
    (including provider defaults on SQL cards). Env ``None`` and SQL default
    URLs are bridged by ``equivalent_embedding_model_identities`` instead of
    rewriting this form.
    """
    if profile.purpose != "embedding":
        raise ProfileActivationError("purpose is not embedding")
    payload = {
        "base_url": profile.base_url,
        "model_id": profile.model_id,
        "parameters": dict(sorted(profile.parameters.items())),
        "provider": profile.provider,
    }
    return json.dumps(payload, separators=(",", ":"), sort_keys=True)


def processing_embedding_model_field(profile: ResolvedAiProfile) -> str:
    """Value stored in ``ProcessingProfile.embedding_model`` for fingerprints.

    Always includes provider id and model id so changing either half of the
    embedding default is treated as a configuration change (#380 / #521 / #465).
    """
    if profile.purpose != "embedding":
        raise ProfileActivationError("purpose is not embedding")
    return canonical_embedding_identity(profile)


def equivalent_embedding_model_identities(embedding_model: str) -> frozenset[str]:
    """Return identity JSON strings that denote the same embedding endpoint.

    For OpenRouter and Ollama, unset ``base_url`` (JSON null) and the provider's
    published default URL are interchangeable. Custom base URLs are not.
    """
    try:
        payload = json.loads(embedding_model)
    except json.JSONDecodeError:
        return frozenset({embedding_model})
    if not isinstance(payload, dict):
        return frozenset({embedding_model})
    provider = payload.get("provider")
    if not isinstance(provider, str):
        return frozenset({embedding_model})
    default = _DEFAULT_BASE_URL_BY_PROVIDER.get(provider.strip().casefold())
    if default is None:
        return frozenset({embedding_model})

    model_id = payload.get("model_id")
    parameters = payload.get("parameters", {})
    if not isinstance(parameters, dict):
        return frozenset({embedding_model})
    sorted_params = dict(sorted(parameters.items()))

    def _dump(base_url: str | None) -> str:
        return json.dumps(
            {
                "base_url": base_url,
                "model_id": model_id,
                "parameters": sorted_params,
                "provider": provider,
            },
            separators=(",", ":"),
            sort_keys=True,
        )

    variants = {_dump(payload.get("base_url") if "base_url" in payload else None)}
    # Always include the input bytes so non-canonical but stored forms still match.
    variants.add(embedding_model)

    base = payload.get("base_url")
    if base is None:
        variants.add(_dump(default))
        return frozenset(variants)
    if isinstance(base, str) and base.strip().rstrip("/") == default.rstrip("/"):
        variants.add(_dump(None))
        variants.add(_dump(default))
    return frozenset(variants)


def equivalent_processing_fingerprints(profile: ProcessingProfile) -> frozenset[str]:
    """Return processing fingerprints interchangeable with *profile*."""
    fingerprints: set[str] = set()
    for embedding_model in equivalent_embedding_model_identities(
        profile.embedding_model
    ):
        fingerprints.add(
            ProcessingProfile(
                chunker_version=profile.chunker_version,
                chunk_size=profile.chunk_size,
                chunk_overlap=profile.chunk_overlap,
                embedding_model=embedding_model,
            ).fingerprint
        )
    return frozenset(fingerprints)
