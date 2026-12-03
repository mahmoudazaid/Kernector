"""HTTP ProviderCardResponse derives models_discovery_status from catalog health (#549)."""

from __future__ import annotations

from domain.providers.system_ai_providers import ProviderCardView
from presentation.http.routes.system_ai import _card


def _view(**overrides) -> ProviderCardView:  # noqa: ANN003
    base = dict(
        provider="openrouter",
        display_name="OpenRouter",
        status="active",
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60.0,
        probe_timeout=None,
        credential_key_hint="cret",
        credential_status="active",
        available_model_count=0,
        allowed_model_count=0,
        supports_embeddings=True,
        models_discovery_status=None,
        catalog_refresh_health=None,
    )
    base.update(overrides)
    return ProviderCardView(**base)  # type: ignore[arg-type]


def test_ok_catalog_health_maps_to_ok_discovery_status() -> None:
    response = _card(_view(catalog_refresh_health="ok", models_discovery_status=None))
    assert response.models_discovery_status == "ok"
    assert response.catalog_refresh_health == "ok"


def test_stale_catalog_health_maps_to_unavailable_discovery_status() -> None:
    response = _card(_view(catalog_refresh_health="stale"))
    assert response.models_discovery_status == "unavailable"


def test_unavailable_catalog_health_maps_to_unavailable_discovery_status() -> None:
    response = _card(_view(catalog_refresh_health="unavailable"))
    assert response.models_discovery_status == "unavailable"


def test_missing_catalog_health_leaves_discovery_status_null() -> None:
    response = _card(_view(catalog_refresh_health=None, models_discovery_status="ok"))
    assert response.models_discovery_status is None
    assert response.catalog_refresh_health is None
