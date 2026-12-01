"""Canonical non-secret embedding identity for #380 fingerprints (#464)."""

from __future__ import annotations

import json

from domain.providers.errors import ProfileActivationError
from domain.providers.profiles import ResolvedAiProfile

__all__ = [
    "canonical_embedding_identity",
    "processing_embedding_model_field",
]


def canonical_embedding_identity(profile: ResolvedAiProfile) -> str:
    """Return the full non-secret embedding identity JSON.

    Includes provider, model id, base URL, and vector-affecting parameters.
    Excludes credential id/secret so key rotation does not force reindex.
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
