"""Ollama provider model catalog adapter (#549 / #551).

Complete-snapshot semantics:
- GET ``{base}/api/tags`` is inventory only (origin-bound redirects; no API key)
- POST ``{base}/api/show`` attests capabilities once per unique tag
- map ``completion`` → chat, ``embedding`` → embedding; ignore other strings
- per-model show miss → unverified empty caps with ``source=ollama:tags``
- usable show with no recognized caps → unverified ``source=ollama:show``
- every show unusable → typed catalog error (abort snapshot)
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import urljoin

import requests

from domain.providers.catalog_errors import (
    CatalogEndpointError,
    CatalogSchemaError,
    CatalogSnapshotError,
)
from domain.providers.connection_url import (
    ConnectionUrlError,
    origins_match,
    validate_redirect_target,
)
from domain.providers.model_capabilities import (
    ModelCapability,
    ProviderModelDescriptor,
)
from domain.providers.system_ai_providers import humanize_model_id

_TAGS_SOURCE = "ollama:tags"
_SHOW_SOURCE = "ollama:show"
_MAX_SAME_ORIGIN_REDIRECTS = 3
_DEFAULT_TIMEOUT = 5.0

_HttpGet = Callable[..., Any]
_HttpPost = Callable[..., Any]

_CAPABILITY_MAP: Mapping[str, ModelCapability] = {
    "completion": ModelCapability.CHAT,
    "embedding": ModelCapability.EMBEDDING,
}


class OllamaModelCatalog:
    """``ProviderModelCatalog`` backed by Ollama ``/api/tags`` + ``/api/show``."""

    def __init__(
        self,
        *,
        http_get: _HttpGet | None = None,
        http_post: _HttpPost | None = None,
        timeout: float = _DEFAULT_TIMEOUT,
    ) -> None:
        self._get = http_get or requests.get
        self._post = http_post or requests.post
        self._timeout = timeout

    def __repr__(self) -> str:
        return "OllamaModelCatalog()"

    def fetch_snapshot(
        self,
        *,
        provider_id: str,
        base_url: str,
        api_key: str | None,
    ) -> Sequence[ProviderModelDescriptor]:
        _ = api_key  # Ollama catalog never transmits credentials.
        root = _normalize_base_url(base_url)
        origin = root.rstrip("/")
        tags_url = urljoin(root if root.endswith("/") else f"{root}/", "api/tags")
        show_url = urljoin(root if root.endswith("/") else f"{root}/", "api/show")
        payload = self._get_json(tags_url, origin=origin)
        model_ids = _parse_tag_names(payload)
        if not model_ids:
            raise CatalogSnapshotError("ollama catalog snapshot is empty")

        known = provider_id.strip() or "ollama"
        descriptors: list[ProviderModelDescriptor] = []
        usable_show_count = 0
        for model_id in model_ids:
            show_payload = self._try_show_json(
                show_url, origin=origin, model_id=model_id
            )
            if show_payload is None:
                descriptors.append(
                    ProviderModelDescriptor(
                        provider_id=known,
                        model_id=model_id,
                        display_name=humanize_model_id(model_id),
                        capabilities=frozenset(),
                        capability_status="unverified",
                        source=_TAGS_SOURCE,
                        verified_at=None,
                    )
                )
                continue
            usable_show_count += 1
            capabilities = _capabilities_from_show(show_payload)
            if capabilities:
                descriptors.append(
                    ProviderModelDescriptor(
                        provider_id=known,
                        model_id=model_id,
                        display_name=humanize_model_id(model_id),
                        capabilities=capabilities,
                        capability_status="verified",
                        source=_SHOW_SOURCE,
                        verified_at=None,
                    )
                )
            else:
                descriptors.append(
                    ProviderModelDescriptor(
                        provider_id=known,
                        model_id=model_id,
                        display_name=humanize_model_id(model_id),
                        capabilities=frozenset(),
                        capability_status="unverified",
                        source=_SHOW_SOURCE,
                        verified_at=None,
                    )
                )

        if usable_show_count == 0:
            raise CatalogEndpointError(
                "ollama show capability attestation failed for all models"
            )
        return tuple(descriptors)

    def _get_json(
        self,
        url: str,
        *,
        origin: str,
        redirects_remaining: int = _MAX_SAME_ORIGIN_REDIRECTS,
    ) -> Mapping[str, Any]:
        try:
            response = self._get(
                url,
                headers=None,
                timeout=self._timeout,
                allow_redirects=False,
            )
        except requests.exceptions.Timeout as error:
            raise CatalogEndpointError("ollama catalog request timed out") from error
        except requests.exceptions.RequestException as error:
            raise CatalogEndpointError(
                "ollama catalog endpoint unavailable"
            ) from error
        except (TypeError, ValueError) as error:
            raise CatalogEndpointError(
                "ollama catalog endpoint unavailable"
            ) from error

        status = getattr(response, "status_code", 0)
        if status in {301, 302, 303, 307, 308}:
            if redirects_remaining <= 0:
                raise CatalogEndpointError(
                    "ollama catalog exceeded same-origin redirect limit"
                )
            location = (getattr(response, "headers", {}) or {}).get("Location")
            if not isinstance(location, str):
                raise CatalogEndpointError(
                    "ollama catalog redirect missing Location"
                )
            try:
                target = validate_redirect_target(origin, location)
            except ConnectionUrlError as error:
                raise CatalogEndpointError(
                    "ollama catalog redirect target invalid"
                ) from error
            if not origins_match(origin, target):
                raise CatalogEndpointError(
                    "ollama catalog rejected cross-origin redirect"
                )
            return self._get_json(
                target,
                origin=origin,
                redirects_remaining=redirects_remaining - 1,
            )

        try:
            response.raise_for_status()
        except requests.exceptions.HTTPError as error:
            status_code = getattr(getattr(error, "response", None), "status_code", None)
            if isinstance(status_code, int):
                raise CatalogEndpointError(
                    f"ollama catalog endpoint returned HTTP {status_code}"
                ) from None
            raise CatalogEndpointError(
                "ollama catalog endpoint unavailable"
            ) from None

        try:
            payload = response.json()
        except ValueError as error:
            raise CatalogSchemaError(
                "ollama catalog response is not JSON"
            ) from error
        if not isinstance(payload, dict):
            raise CatalogSchemaError(
                "ollama catalog top-level payload must be an object"
            )
        return payload

    def _try_show_json(
        self,
        url: str,
        *,
        origin: str,
        model_id: str,
        redirects_remaining: int = _MAX_SAME_ORIGIN_REDIRECTS,
    ) -> Mapping[str, Any] | None:
        """Return usable show JSON object, or None on per-model failure."""
        body = {"model": model_id}
        try:
            response = self._post(
                url,
                json=body,
                headers=None,
                timeout=self._timeout,
                allow_redirects=False,
            )
        except (
            requests.exceptions.Timeout,
            requests.exceptions.RequestException,
            TypeError,
            ValueError,
        ):
            return None

        status = getattr(response, "status_code", 0)
        if status in {307, 308}:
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
            return self._try_show_json(
                target,
                origin=origin,
                model_id=model_id,
                redirects_remaining=redirects_remaining - 1,
            )
        if status in {301, 302, 303}:
            return None

        try:
            response.raise_for_status()
        except requests.exceptions.HTTPError:
            return None

        try:
            payload = response.json()
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        return payload


def _normalize_base_url(base_url: str) -> str:
    value = (base_url or "").strip()
    if not value:
        raise CatalogSnapshotError("base_url is required")
    return value.rstrip("/")


def _parse_tag_names(payload: Mapping[str, Any]) -> list[str]:
    models = payload.get("models")
    if models is None:
        raise CatalogSchemaError("ollama tags payload missing models array")
    if not isinstance(models, list):
        raise CatalogSchemaError("ollama tags models must be an array")
    names: list[str] = []
    seen: set[str] = set()
    for entry in models:
        if not isinstance(entry, Mapping):
            continue
        name = entry.get("name")
        if not isinstance(name, str):
            continue
        model_id = name.strip()
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        names.append(model_id)
    return names


def _capabilities_from_show(payload: Mapping[str, Any]) -> frozenset[ModelCapability]:
    raw = payload.get("capabilities")
    if not isinstance(raw, list):
        return frozenset()
    found: set[ModelCapability] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        mapped = _CAPABILITY_MAP.get(item.strip())
        if mapped is not None:
            found.add(mapped)
    return frozenset(found)
