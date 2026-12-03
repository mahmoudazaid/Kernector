"""HTTP ProviderCardResponse exposes catalog_refresh_health only (#552)."""

from __future__ import annotations

import pytest

from domain.providers.system_ai_providers import ProviderCardView
from presentation.cli.export_openapi import export_openapi_document
from presentation.http.routes.system_ai import ProviderCardResponse, _card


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
        catalog_refresh_health=None,
    )
    base.update(overrides)
    return ProviderCardView(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "health",
    ["ok", "stale", "unavailable", None],
)
def test_card_passes_through_catalog_refresh_health(
    health: str | None,
) -> None:
    response = _card(_view(catalog_refresh_health=health))
    assert response.catalog_refresh_health == health
    assert "models_discovery_status" not in response.model_dump()
    assert "models_discovery_status" not in ProviderCardResponse.model_fields


def test_openapi_provider_card_has_no_models_discovery_status() -> None:
    document = export_openapi_document()
    schemas = document["components"]["schemas"]  # type: ignore[index]
    properties = schemas["ProviderCardResponse"]["properties"]
    assert "models_discovery_status" not in properties
    assert "catalog_refresh_health" in properties
