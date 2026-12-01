"""Catalog adapter registry resolves by provider_id without core branching (#533)."""

from __future__ import annotations

from typing import Sequence

import pytest

from composition.providers.catalog_registry import (
    CatalogAdapterRegistry,
    UnknownCatalogAdapterError,
)
from domain.providers.model_capabilities import (
    ModelCapability,
    ProviderModelDescriptor,
)


class _FakeCatalog:
    def __init__(self, label: str) -> None:
        self.label = label

    def fetch_snapshot(
        self,
        *,
        provider_id: str,
        base_url: str,
        api_key: str | None,
    ) -> Sequence[ProviderModelDescriptor]:
        return (
            ProviderModelDescriptor(
                provider_id=provider_id,
                model_id=f"{self.label}/model",
                display_name=self.label,
                capabilities=frozenset({ModelCapability.CHAT}),
                capability_status="verified",
                source=f"{self.label}:models",
            ),
        )


def test_registry_resolves_adapter_by_provider_id() -> None:
    openrouter = _FakeCatalog("openrouter")
    registry = CatalogAdapterRegistry({"openrouter": openrouter})
    assert registry.get("openrouter") is openrouter


def test_registry_fails_closed_for_unknown_provider() -> None:
    registry = CatalogAdapterRegistry({"openrouter": _FakeCatalog("openrouter")})
    with pytest.raises(UnknownCatalogAdapterError):
        registry.get("anthropic")


def test_registering_second_adapter_requires_no_core_rule_changes() -> None:
    openrouter = _FakeCatalog("openrouter")
    other = _FakeCatalog("other")
    registry = CatalogAdapterRegistry(
        {
            "openrouter": openrouter,
            "other": other,
        }
    )
    assert registry.get("other") is other
    assert registry.get("openrouter") is openrouter


def test_registry_has_adapter_reports_registration() -> None:
    registry = CatalogAdapterRegistry({"openrouter": _FakeCatalog("openrouter")})
    assert registry.has("openrouter") is True
    assert registry.has("ollama") is False
