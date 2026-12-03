"""Production-shaped catalog seeding for tests (#549 / #551).

Seed only via ``get_connection_fingerprint`` → ``apply_catalog_refresh``
(+ ``set_model_enabled`` when enabled rows are required). Never insert model
rows directly and never call ``add_model``.

Verified Ollama descriptors use ``source=ollama:show`` (capability attestation);
``ollama:tags`` is inventory-only / unverified.
"""

from __future__ import annotations

from collections.abc import Sequence

from domain.providers.catalog_policy import (
    OLLAMA_CATALOG_POLICY,
    OPENROUTER_CATALOG_POLICY,
    CatalogReconcilePolicy,
)
from domain.providers.model_capabilities import (
    ModelCapability,
    ProviderModelDescriptor,
)
from domain.providers.system_ai_providers import ProviderModelView

__all__ = ["seed_catalog_models"]

_DEFAULT_VERIFIED_AT = "2026-01-01T00:00:00+00:00"


def seed_catalog_models(
    repo: object,
    provider_id: str,
    specs: Sequence[tuple[str, frozenset[ModelCapability]]],
    *,
    enabled: bool = True,
    display_names: dict[str, str] | None = None,
    verified_at: str = _DEFAULT_VERIFIED_AT,
    policy: CatalogReconcilePolicy | None = None,
    source: str | None = None,
) -> tuple[ProviderModelView, ...]:
    """Apply a complete catalog snapshot, then optionally enable seeded rows."""
    known = provider_id.strip().lower()
    resolved_policy = policy or (
        OLLAMA_CATALOG_POLICY if known == "ollama" else OPENROUTER_CATALOG_POLICY
    )
    resolved_source = source or (
        "ollama:show" if known == "ollama" else f"{known}:models"
    )
    names = display_names or {}
    fingerprint = repo.get_connection_fingerprint(known)  # type: ignore[attr-defined]
    if fingerprint is None:
        raise AssertionError(f"provider {known!r} has no connection fingerprint")
    snapshot = tuple(
        ProviderModelDescriptor(
            provider_id=known,
            model_id=model_id,
            display_name=names.get(model_id, model_id),
            capabilities=capabilities,
            capability_status="verified",
            source=resolved_source,
        )
        for model_id, capabilities in specs
    )
    repo.apply_catalog_refresh(  # type: ignore[attr-defined]
        provider_id=known,
        snapshot=snapshot,
        verified_at=verified_at,
        expected=fingerprint,
        policy=resolved_policy,
    )
    if enabled:
        for model_id, _caps in specs:
            repo.set_model_enabled(known, model_id, enabled=True)  # type: ignore[attr-defined]
    wanted = {model_id for model_id, _ in specs}
    return tuple(
        model
        for model in repo.list_models(known)  # type: ignore[attr-defined]
        if model.model_id in wanted
    )
