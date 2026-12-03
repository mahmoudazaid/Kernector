"""Canonical non-secret embedding identity for #380 fingerprints (#464)."""

from __future__ import annotations

import json

from domain.providers.errors import ProfileActivationError
from domain.providers.profiles import ResolvedAiProfile
from domain.providers.system_ai_providers import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OPENROUTER_BASE_URL,
)

__all__ = [
    "canonical_embedding_identity",
    "processing_embedding_model_field",
]

# Env bootstrap often leaves base_url unset (None) while SQL connections store
# the provider default URL. Vectors are identical; identity must not diverge.
_DEFAULT_BASE_URL_BY_PROVIDER: dict[str, str] = {
    "openrouter": DEFAULT_OPENROUTER_BASE_URL,
    "ollama": DEFAULT_OLLAMA_BASE_URL,
}


def _canonical_base_url_for_identity(
    provider: str, base_url: str | None
) -> str | None:
    """Treat unset and provider-default base URLs as the same identity value."""
    if base_url is None:
        return None
    stripped = base_url.strip()
    if not stripped:
        return None
    default = _DEFAULT_BASE_URL_BY_PROVIDER.get(provider.strip().casefold())
    if default is not None and stripped.rstrip("/") == default.rstrip("/"):
        return None
    return stripped


def canonical_embedding_identity(profile: ResolvedAiProfile) -> str:
    """Return the full non-secret embedding identity JSON.

    Includes provider, model id, base URL, and vector-affecting parameters.
    Excludes credential id/secret so key rotation does not force reindex.
    Unset and provider-default base URLs canonicalize to null so env→SQL
    migration (#466) does not force Workspace reindex.
    """
    if profile.purpose != "embedding":
        raise ProfileActivationError("purpose is not embedding")
    payload = {
        "base_url": _canonical_base_url_for_identity(
            profile.provider, profile.base_url
        ),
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
