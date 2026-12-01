"""Detect-and-create / update AI connections from URL + optional API key."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from domain.providers.connection_url import (
    ConnectionUrlError,
    normalize_connection_url,
)
from domain.providers.errors import ProfileCredentialError
from domain.providers.system_ai_providers import (
    DEFAULT_OLLAMA_PROBE_TIMEOUT,
    DEFAULT_PROVIDER_TIMEOUT,
    ModelsDiscoveryStatus,
    ProviderCardView,
    SystemAiV1ProviderId,
    display_name_for,
)

__all__ = [
    "DetectAndCreateAiConnection",
    "DetectAndCreateAiConnectionRequest",
    "DetectAndUpdateAiConnection",
    "DetectAndUpdateAiConnectionRequest",
    "DetectAiConnectionResult",
    "RediscoverProviderModels",
    "UnsupportedAiServiceError",
]


class UnsupportedAiServiceError(ValueError):
    """Remote service could not be identified as a supported AI integration."""

    def __init__(self) -> None:
        super().__init__("Unsupported AI service")


class _Detector(Protocol):
    def detect(self, *, base_url: str, api_key: str | None) -> str | None: ...


class _Discoverer(Protocol):
    def discover(
        self, *, provider: str, base_url: str, api_key: str | None
    ) -> Sequence[str]: ...


class _CatalogRefreshResult(Protocol):
    @property
    def card(self) -> ProviderCardView: ...


class _CatalogRefresh(Protocol):
    def execute(self, provider_id: str) -> _CatalogRefreshResult: ...


class _Repository(Protocol):
    def get_provider_card(self, provider: str) -> ProviderCardView | None: ...

    def upsert_openrouter(
        self,
        *,
        base_url: str | None,
        request_timeout: float,
        api_key: str | None,
        actor_user_id: str,
        display_name: str | None = None,
    ) -> ProviderCardView: ...

    def upsert_ollama(
        self,
        *,
        base_url: str | None,
        request_timeout: float,
        probe_timeout: float | None,
        display_name: str | None = None,
    ) -> ProviderCardView: ...

    def list_models(self, provider: str) -> Sequence[object]: ...

    def remove_model(self, provider: str, model_id: str) -> None: ...

    def add_model(
        self,
        provider: str,
        *,
        model_id: str,
        display_name: str | None,
        discovery: dict[str, bool] | None = None,
    ) -> object: ...

    def reveal_active_secret(self, provider: str) -> str | None: ...


@dataclass(frozen=True, slots=True)
class DetectAndCreateAiConnectionRequest:
    base_url: str
    api_key: str | None
    actor_user_id: str


@dataclass(frozen=True, slots=True)
class DetectAndUpdateAiConnectionRequest:
    provider: SystemAiV1ProviderId
    base_url: str
    api_key: str | None
    actor_user_id: str


@dataclass(frozen=True, slots=True)
class DetectAiConnectionResult:
    card: ProviderCardView

    def __repr__(self) -> str:
        return f"DetectAiConnectionResult(provider={self.card.provider})"


def _with_discovery(
    card: ProviderCardView, status: ModelsDiscoveryStatus
) -> ProviderCardView:
    return replace(card, models_discovery_status=status)


class DetectAndCreateAiConnection:
    def __init__(
        self,
        *,
        repository: _Repository,
        detector: _Detector,
        discoverer: _Discoverer,
        catalog_refresh: _CatalogRefresh | None = None,
    ) -> None:
        self._repository = repository
        self._detector = detector
        self._discoverer = discoverer
        self._catalog_refresh = catalog_refresh

    def execute(
        self, request: DetectAndCreateAiConnectionRequest
    ) -> DetectAiConnectionResult:
        url = _normalize_or_unsupported(request.base_url)
        key = _optional_key(request.api_key)
        provider = self._detector.detect(base_url=url, api_key=key)
        if provider not in {"openrouter", "ollama"}:
            raise UnsupportedAiServiceError()
        if provider == "openrouter" and not key:
            raise ProfileCredentialError(
                "openrouter_api_key is required to configure OpenRouter"
            )
        card = _persist(
            self._repository,
            provider=provider,
            base_url=url,
            api_key=key,
            actor_user_id=request.actor_user_id,
        )
        return DetectAiConnectionResult(
            card=_after_persist(
                self._repository,
                self._discoverer,
                catalog_refresh=self._catalog_refresh,
                provider=provider,
                base_url=url,
                api_key=key,
                card=card,
            )
        )


class DetectAndUpdateAiConnection:
    def __init__(
        self,
        *,
        repository: _Repository,
        detector: _Detector,
        discoverer: _Discoverer,
        resolve_api_key: Callable[[str], str | None],
        catalog_refresh: _CatalogRefresh | None = None,
    ) -> None:
        self._repository = repository
        self._detector = detector
        self._discoverer = discoverer
        self._resolve_api_key = resolve_api_key
        self._catalog_refresh = catalog_refresh

    def execute(
        self, request: DetectAndUpdateAiConnectionRequest
    ) -> DetectAiConnectionResult:
        expected = request.provider
        url = _normalize_or_unsupported(request.base_url)
        supplied = _optional_key(request.api_key)
        probe_key = supplied or self._resolve_api_key(expected)
        provider = self._detector.detect(base_url=url, api_key=probe_key)
        if provider != expected:
            raise UnsupportedAiServiceError()
        if provider == "openrouter" and not probe_key:
            raise ProfileCredentialError(
                "openrouter_api_key is required to configure OpenRouter"
            )
        card = _persist(
            self._repository,
            provider=provider,
            base_url=url,
            api_key=supplied,
            actor_user_id=request.actor_user_id,
        )
        return DetectAiConnectionResult(
            card=_after_persist(
                self._repository,
                self._discoverer,
                catalog_refresh=self._catalog_refresh,
                provider=provider,
                base_url=url,
                api_key=probe_key,
                card=card,
            )
        )


class RediscoverProviderModels:
    """Legacy Ollama rediscovery. OpenRouter uses catalog refresh instead."""

    def __init__(
        self,
        *,
        repository: _Repository,
        discoverer: _Discoverer,
        resolve_api_key: Callable[[str], str | None],
        catalog_refresh: _CatalogRefresh | None = None,
    ) -> None:
        self._repository = repository
        self._discoverer = discoverer
        self._resolve_api_key = resolve_api_key
        self._catalog_refresh = catalog_refresh

    def execute(self, provider: str) -> DetectAiConnectionResult:
        known = provider.strip().lower()
        card = self._repository.get_provider_card(known)
        if card is None or not card.base_url:
            raise UnsupportedAiServiceError()
        if known == "openrouter":
            if self._catalog_refresh is None:
                raise UnsupportedAiServiceError()
            return DetectAiConnectionResult(
                card=self._catalog_refresh.execute("openrouter").card
            )
        key = self._resolve_api_key(known)
        return DetectAiConnectionResult(
            card=_discover_into(
                self._repository,
                self._discoverer,
                provider=known,
                base_url=card.base_url,
                api_key=key,
                card=card,
            )
        )


def _normalize_or_unsupported(raw: str) -> str:
    try:
        return normalize_connection_url(raw)
    except ConnectionUrlError as error:
        raise UnsupportedAiServiceError() from error


def _optional_key(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = raw.strip()
    return value or None


def _persist(
    repository: _Repository,
    *,
    provider: str,
    base_url: str,
    api_key: str | None,
    actor_user_id: str,
) -> ProviderCardView:
    if provider == "openrouter":
        return repository.upsert_openrouter(
            display_name=display_name_for("openrouter"),
            base_url=base_url,
            request_timeout=DEFAULT_PROVIDER_TIMEOUT,
            api_key=api_key,
            actor_user_id=actor_user_id,
        )
    return repository.upsert_ollama(
        display_name=display_name_for("ollama"),
        base_url=base_url,
        request_timeout=DEFAULT_PROVIDER_TIMEOUT,
        probe_timeout=DEFAULT_OLLAMA_PROBE_TIMEOUT,
    )


def _after_persist(
    repository: _Repository,
    discoverer: _Discoverer,
    *,
    catalog_refresh: _CatalogRefresh | None,
    provider: str,
    base_url: str,
    api_key: str | None,
    card: ProviderCardView,
) -> ProviderCardView:
    """OpenRouter uses catalog evidence; Ollama keeps legacy rediscovery."""
    if provider == "openrouter":
        if catalog_refresh is None:
            return card
        return catalog_refresh.execute("openrouter").card
    return _discover_into(
        repository,
        discoverer,
        provider=provider,
        base_url=base_url,
        api_key=api_key,
        card=card,
    )


def _discover_into(
    repository: _Repository,
    discoverer: _Discoverer,
    *,
    provider: str,
    base_url: str,
    api_key: str | None,
    card: ProviderCardView,
) -> ProviderCardView:
    """Legacy Ollama ID discovery — not used for OpenRouter catalog evidence.

    Reconcile in place: keep existing rows (and their ``enabled`` state), insert
    only newly reported ids, and remove ids the server no longer reports.
    """
    try:
        model_ids = list(discoverer.discover(
            provider=provider, base_url=base_url, api_key=api_key
        ))
    except Exception:
        return _with_discovery(card, "unavailable")

    existing_ids: set[str] = set()
    for model in repository.list_models(provider):
        model_id = getattr(model, "model_id", None)
        if isinstance(model_id, str) and model_id:
            existing_ids.add(model_id)

    discovered_ids = {model_id for model_id in model_ids if model_id}
    for model_id in existing_ids - discovered_ids:
        try:
            repository.remove_model(provider, model_id)
        except Exception:
            continue

    discovery = (
        {"supports_chat": True, "supports_embedding": False}
        if provider == "ollama"
        else None
    )
    for model_id in model_ids:
        if model_id in existing_ids:
            continue
        try:
            repository.add_model(
                provider,
                model_id=model_id,
                display_name=None,
                discovery=discovery,
            )
        except Exception:
            continue
    refreshed = repository.get_provider_card(provider) or card
    return _with_discovery(refreshed, "ok")
