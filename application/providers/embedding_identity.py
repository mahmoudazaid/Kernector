"""Canonical non-secret embedding identity for #380 fingerprints (#464)."""

from __future__ import annotations

import json

from domain.providers.errors import ProfileActivationError
from domain.providers.profiles import ResolvedAiProfile

__all__ = ["canonical_embedding_identity"]


def canonical_embedding_identity(profile: ResolvedAiProfile) -> str:
    """Return a stable identity string for ProcessingProfile.embedding_model.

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
