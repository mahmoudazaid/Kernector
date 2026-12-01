"""Origin-bound probes for AI connection auto-detection and model discovery."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import requests

from domain.providers.connection_url import (
    ConnectionUrlError,
    origins_match,
    validate_redirect_target,
)

DETECT_PROBE_TIMEOUT = 5.0
_MAX_SAME_ORIGIN_REDIRECTS = 3

_HttpGet = Callable[..., Any]


def _looks_like_ollama(payload: object) -> bool:
    if not isinstance(payload, Mapping):
        return False
    models = payload.get("models")
    if not isinstance(models, list):
        return False
    if not models:
        # Empty tags list is still a valid Ollama response shape.
        return True
    for entry in models:
        if isinstance(entry, Mapping) and isinstance(entry.get("name"), str):
            return True
    return False


def _looks_like_openrouter(payload: object) -> bool:
    if not isinstance(payload, Mapping):
        return False
    data = payload.get("data")
    if not isinstance(data, list):
        return False
    if payload.get("object") == "list":
        return True
    for entry in data:
        if not isinstance(entry, Mapping):
            continue
        model_id = entry.get("id")
        if isinstance(model_id, str) and model_id:
            return True
    return False


def _extract_ollama_models(payload: Mapping[str, Any]) -> list[str]:
    models: list[str] = []
    raw = payload.get("models", [])
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, Mapping):
                name = entry.get("name")
                if isinstance(name, str) and name.strip():
                    models.append(name.strip())
    return models


def _extract_openrouter_models(payload: Mapping[str, Any]) -> list[str]:
    models: list[str] = []
    raw = payload.get("data", [])
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, Mapping):
                model_id = entry.get("id")
                if isinstance(model_id, str) and model_id.strip():
                    models.append(model_id.strip())
    return models


class AiConnectionDetector:
    """Detect supported AI integrations from adapter behavior (not key prefixes)."""

    def __init__(
        self,
        *,
        http_get: _HttpGet | None = None,
        timeout: float = DETECT_PROBE_TIMEOUT,
    ) -> None:
        self._get = http_get or requests.get
        self._timeout = timeout

    def detect(self, *, base_url: str, api_key: str | None) -> str | None:
        root = base_url.rstrip("/")
        ollama_hit = self._probe_ollama(root)
        openrouter_anon = self._probe_openrouter(root, api_key=None)
        if ollama_hit and openrouter_anon:
            return None
        if ollama_hit:
            return "ollama"
        if openrouter_anon:
            return "openrouter"
        # Only send the API key when anonymous probes could not identify the
        # service, and only to the validated origin's OpenRouter models path.
        if api_key:
            if self._probe_openrouter(root, api_key=api_key):
                return "openrouter"
        return None

    def _probe_ollama(self, root: str) -> bool:
        payload = self._get_json(
            f"{root}/api/tags",
            headers=None,
            origin=root,
        )
        return _looks_like_ollama(payload)

    def _probe_openrouter(self, root: str, *, api_key: str | None) -> bool:
        headers: dict[str, str] | None = None
        if api_key:
            headers = {"Authorization": f"Bearer {api_key}"}
        payload = self._get_json(
            f"{root}/models",
            headers=headers,
            origin=root,
        )
        return _looks_like_openrouter(payload)

    def _get_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None,
        origin: str,
        redirects_remaining: int = _MAX_SAME_ORIGIN_REDIRECTS,
    ) -> object | None:
        try:
            response = self._get(
                url,
                headers=dict(headers) if headers else None,
                timeout=self._timeout,
                allow_redirects=False,
            )
        except (requests.exceptions.RequestException, TypeError, ValueError):
            return None
        status = getattr(response, "status_code", 0)
        if status in {301, 302, 303, 307, 308}:
            if redirects_remaining <= 0:
                return None
            location = (getattr(response, "headers", {}) or {}).get("Location")
            if not isinstance(location, str):
                return None
            try:
                target = validate_redirect_target(origin, location)
            except ConnectionUrlError:
                return None
            if not origins_match(origin, target):
                return None
            # Same-origin redirect only; re-issue without changing Authorization host.
            return self._get_json(
                target,
                headers=headers,
                origin=origin,
                redirects_remaining=redirects_remaining - 1,
            )
        try:
            response.raise_for_status()
            return response.json()
        except (requests.exceptions.RequestException, ValueError, TypeError):
            return None


class AiConnectionDiscoverer:
    """List backend-verified model ids through the detected adapter."""

    def __init__(
        self,
        *,
        http_get: _HttpGet | None = None,
        timeout: float = DETECT_PROBE_TIMEOUT,
    ) -> None:
        self._detector = AiConnectionDetector(http_get=http_get, timeout=timeout)
        self._get = http_get or requests.get
        self._timeout = timeout

    def discover(
        self, *, provider: str, base_url: str, api_key: str | None
    ) -> Sequence[str]:
        root = base_url.rstrip("/")
        if provider == "ollama":
            payload = self._detector._get_json(  # noqa: SLF001 — shared GET helper
                f"{root}/api/tags",
                headers=None,
                origin=root,
            )
            if not isinstance(payload, Mapping) or not _looks_like_ollama(payload):
                raise RuntimeError("ollama model discovery failed")
            return _extract_ollama_models(payload)
        if provider == "openrouter":
            headers = (
                {"Authorization": f"Bearer {api_key}"} if api_key else None
            )
            payload = self._detector._get_json(  # noqa: SLF001
                f"{root}/models",
                headers=headers,
                origin=root,
            )
            if not isinstance(payload, Mapping) or not _looks_like_openrouter(
                payload
            ):
                raise RuntimeError("openrouter model discovery failed")
            return _extract_openrouter_models(payload)
        raise RuntimeError("unsupported provider for discovery")
