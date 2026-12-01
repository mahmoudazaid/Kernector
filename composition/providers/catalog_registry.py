"""Composition-owned provider catalog adapter registry (#533).

Core refresh orchestration resolves adapters by ``provider_id`` only. Adding a
provider catalog adapter means registering it here and passing the shared
conformance suite — not editing refresh/default rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from application.providers.refresh_provider_model_catalog import (
    UnknownCatalogAdapterError,
)
from domain.providers.ports import ProviderModelCatalog

__all__ = ["CatalogAdapterRegistry", "UnknownCatalogAdapterError"]


@dataclass(frozen=True, slots=True)
class CatalogAdapterRegistry:
    """Map of ``provider_id`` → ``ProviderModelCatalog`` adapters."""

    _adapters: Mapping[str, ProviderModelCatalog]

    def has(self, provider_id: str) -> bool:
        return provider_id.strip() in self._adapters

    def get(self, provider_id: str) -> ProviderModelCatalog:
        key = provider_id.strip()
        try:
            return self._adapters[key]
        except KeyError as error:
            raise UnknownCatalogAdapterError(key) from error
