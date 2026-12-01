"""Refresh provider model catalog from registered adapter evidence (#533)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from domain.providers.catalog_errors import CatalogSnapshotError
from domain.providers.errors import ProfileValidationError
from domain.providers.model_capabilities import (
    CatalogRefreshHealth,
    ProviderModelDescriptor,
)
from domain.providers.ports import ProviderModelCatalog
from domain.providers.system_ai_providers import (
    ConnectionRefreshFingerprint,
    ProviderCardView,
    SystemAiDefaults,
)

__all__ = [
    "RefreshProviderModelCatalog",
    "RefreshProviderModelCatalogResult",
]


class _Repository(Protocol):
    def get_provider_card(self, provider: str) -> ProviderCardView | None: ...

    def get_connection_fingerprint(
        self, provider_id: str
    ) -> ConnectionRefreshFingerprint | None: ...

    def apply_catalog_refresh(
        self,
        *,
        provider_id: str,
        snapshot: Sequence[ProviderModelDescriptor],
        verified_at: str,
        expected: ConnectionRefreshFingerprint,
    ) -> SystemAiDefaults: ...

    def mark_catalog_refresh_health(
        self,
        provider_id: str,
        *,
        health: CatalogRefreshHealth,
        attempted_at: str,
    ) -> ProviderCardView: ...


class _CatalogRegistry(Protocol):
    def has(self, provider_id: str) -> bool: ...

    def get(self, provider_id: str) -> ProviderModelCatalog: ...


class UnknownCatalogAdapterError(LookupError):
    def __init__(self, provider_id: str) -> None:
        self.provider_id = provider_id
        super().__init__(f"no catalog adapter registered for {provider_id!r}")


@dataclass(frozen=True, slots=True)
class RefreshProviderModelCatalogResult:
    card: ProviderCardView
    defaults: SystemAiDefaults
    model_count: int


class RefreshProviderModelCatalog:
    """Fetch a complete catalog snapshot outside TX, then apply atomically."""

    def __init__(
        self,
        *,
        repository: _Repository,
        registry: _CatalogRegistry,
        resolve_api_key: Callable[[str], str | None],
        clock: Callable[[], datetime] | None = None,
        legacy_fallback: ProviderModelCatalog | None = None,
    ) -> None:
        self._repository = repository
        self._registry = registry
        self._resolve_api_key = resolve_api_key
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        # Temporary until Ollama catalog adapter ticket — remove with that work.
        self._legacy_fallback = legacy_fallback

    def execute(self, provider_id: str) -> RefreshProviderModelCatalogResult:
        known = provider_id.strip().lower()
        if not known:
            raise ProfileValidationError("provider is required")
        card = self._repository.get_provider_card(known)
        if card is None or not card.base_url:
            raise ProfileValidationError("provider is not configured")
        if card.status != "active":
            raise ProfileValidationError("provider is not active")
        fingerprint = self._repository.get_connection_fingerprint(known)
        if fingerprint is None or fingerprint.status != "active":
            raise ProfileValidationError("provider is not active")

        adapter = self._resolve_adapter(known)
        attempted_at = self._clock().isoformat()
        api_key = self._resolve_api_key(known)
        try:
            snapshot = tuple(
                adapter.fetch_snapshot(
                    provider_id=known,
                    base_url=card.base_url,
                    api_key=api_key,
                )
            )
        except CatalogSnapshotError:
            updated = self._repository.mark_catalog_refresh_health(
                known, health="unavailable", attempted_at=attempted_at
            )
            defaults = _safe_defaults(self._repository)
            return RefreshProviderModelCatalogResult(
                card=updated,
                defaults=defaults,
                model_count=0,
            )
        except Exception:
            updated = self._repository.mark_catalog_refresh_health(
                known, health="stale", attempted_at=attempted_at
            )
            defaults = _safe_defaults(self._repository)
            return RefreshProviderModelCatalogResult(
                card=updated,
                defaults=defaults,
                model_count=0,
            )

        verified_at = self._clock().isoformat()
        defaults = self._repository.apply_catalog_refresh(
            provider_id=known,
            snapshot=snapshot,
            verified_at=verified_at,
            expected=fingerprint,
        )
        refreshed = self._repository.get_provider_card(known) or card
        return RefreshProviderModelCatalogResult(
            card=refreshed,
            defaults=defaults,
            model_count=len(snapshot),
        )

    def _resolve_adapter(self, provider_id: str) -> ProviderModelCatalog:
        if self._registry.has(provider_id):
            return self._registry.get(provider_id)
        if self._legacy_fallback is not None:
            return self._legacy_fallback
        raise UnknownCatalogAdapterError(provider_id)


def _safe_defaults(repository: _Repository) -> SystemAiDefaults:
    get_defaults = getattr(repository, "get_defaults", None)
    if callable(get_defaults):
        return get_defaults()
    return SystemAiDefaults(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
    )
