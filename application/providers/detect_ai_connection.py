"""Detect-and-create / update AI connections from URL + optional API key."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from domain.providers.connection_url import (
    ConnectionUrlError,
    normalize_connection_url,
)
from domain.providers.errors import ProfileCredentialError
from domain.providers.system_ai_providers import (
    DEFAULT_OLLAMA_PROBE_TIMEOUT,
    DEFAULT_PROVIDER_TIMEOUT,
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


class DetectAndCreateAiConnection:
    def __init__(
        self,
        *,
        repository: _Repository,
        detector: _Detector,
        catalog_refresh: _CatalogRefresh,
    ) -> None:
        self._repository = repository
        self._detector = detector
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
                catalog_refresh=self._catalog_refresh,
                provider=provider,
                card=card,
            )
        )


class DetectAndUpdateAiConnection:
    def __init__(
        self,
        *,
        repository: _Repository,
        detector: _Detector,
        resolve_api_key: Callable[[str], str | None],
        catalog_refresh: _CatalogRefresh,
    ) -> None:
        self._repository = repository
        self._detector = detector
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
                catalog_refresh=self._catalog_refresh,
                provider=provider,
                card=card,
            )
        )


class RediscoverProviderModels:
    """Thin alias of catalog refresh (legacy route compatibility)."""

    def __init__(
        self,
        *,
        catalog_refresh: _CatalogRefresh,
    ) -> None:
        self._catalog_refresh = catalog_refresh

    def execute(self, provider: str) -> DetectAiConnectionResult:
        known = provider.strip().lower()
        if not known:
            raise UnsupportedAiServiceError()
        return DetectAiConnectionResult(
            card=self._catalog_refresh.execute(known).card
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
    *,
    catalog_refresh: _CatalogRefresh,
    provider: str,
    card: ProviderCardView,
) -> ProviderCardView:
    return catalog_refresh.execute(provider).card
