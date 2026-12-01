"""OpenRouter provider model catalog adapter (#533 reference implementation).

Complete-snapshot semantics:
- GET ``{base}/models?output_modalities=text``
- GET ``{base}/embeddings/models``
- both must succeed and pass top-level schema validation before returning
- merge by exact model ID only; never infer from vendor prefixes
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence
from urllib.parse import urljoin

from domain.providers.catalog_errors import (
    CatalogEndpointError,
    CatalogSchemaError,
    CatalogSnapshotError,
)
from domain.providers.model_capabilities import (
    ModelCapability,
    ProviderModelDescriptor,
)

_CHAT_SOURCE = "openrouter:models"
_EMBEDDING_SOURCE = "openrouter:embeddings"
_MERGED_SOURCE = "openrouter:models+embeddings"


class OpenRouterModelCatalog:
    """``ProviderModelCatalog`` backed by OpenRouter official catalog endpoints."""

    def __init__(
        self,
        *,
        transport: Any | None = None,
        timeout: float = 30.0,
    ) -> None:
        import httpx

        self._httpx = httpx
        self._client = httpx.Client(timeout=timeout, transport=transport)

    def __repr__(self) -> str:
        return "OpenRouterModelCatalog()"

    def fetch_snapshot(
        self,
        *,
        provider_id: str,
        base_url: str,
        api_key: str | None,
    ) -> Sequence[ProviderModelDescriptor]:
        root = _normalize_base_url(base_url)
        headers = _auth_headers(api_key)
        chat_payload = self._get_json(
            urljoin(root, "models?output_modalities=text"),
            headers=headers,
        )
        embedding_payload = self._get_json(
            urljoin(root, "embeddings/models"),
            headers=headers,
        )
        chat_ids = _parse_model_entries(chat_payload, endpoint="models")
        embedding_ids = _parse_model_entries(
            embedding_payload, endpoint="embeddings/models"
        )
        if not chat_ids and not embedding_ids:
            raise CatalogSnapshotError("openrouter catalog snapshot is empty")
        return _merge_descriptors(
            provider_id=provider_id.strip() or "openrouter",
            chat_ids=chat_ids,
            embedding_ids=embedding_ids,
        )

    def _get_json(
        self, url: str, *, headers: Mapping[str, str]
    ) -> Mapping[str, Any]:
        try:
            response = self._client.get(url, headers=dict(headers))
            response.raise_for_status()
        except self._httpx.TimeoutException as error:
            raise CatalogEndpointError("openrouter catalog request timed out") from error
        except self._httpx.HTTPStatusError as error:
            status = error.response.status_code
            raise CatalogEndpointError(
                f"openrouter catalog endpoint returned HTTP {status}"
            ) from None
        except self._httpx.HTTPError as error:
            raise CatalogEndpointError(
                "openrouter catalog endpoint unavailable"
            ) from error
        try:
            payload = response.json()
        except ValueError as error:
            raise CatalogSchemaError(
                "openrouter catalog response is not JSON"
            ) from error
        if not isinstance(payload, dict):
            raise CatalogSchemaError(
                "openrouter catalog top-level payload must be an object"
            )
        return payload


def _normalize_base_url(base_url: str) -> str:
    value = (base_url or "").strip()
    if not value:
        raise CatalogSnapshotError("base_url is required")
    return value if value.endswith("/") else f"{value}/"


def _auth_headers(api_key: str | None) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    return headers


def _parse_model_entries(
    payload: Mapping[str, Any], *, endpoint: str
) -> dict[str, str]:
    data = payload.get("data")
    if data is None:
        raise CatalogSchemaError(
            f"openrouter {endpoint} payload missing data array"
        )
    if not isinstance(data, list):
        raise CatalogSchemaError(
            f"openrouter {endpoint} data must be an array"
        )
    by_id: dict[str, str] = {}
    for entry in data:
        if not isinstance(entry, dict):
            continue
        model_id = entry.get("id")
        if not isinstance(model_id, str) or not model_id.strip():
            continue
        mid = model_id.strip()
        name = entry.get("name")
        display = name.strip() if isinstance(name, str) and name.strip() else mid
        by_id[mid] = display
    return by_id


def _merge_descriptors(
    *,
    provider_id: str,
    chat_ids: Mapping[str, str],
    embedding_ids: Mapping[str, str],
) -> tuple[ProviderModelDescriptor, ...]:
    all_ids = sorted(set(chat_ids) | set(embedding_ids))
    descriptors: list[ProviderModelDescriptor] = []
    for model_id in all_ids:
        caps: set[ModelCapability] = set()
        if model_id in chat_ids:
            caps.add(ModelCapability.CHAT)
        if model_id in embedding_ids:
            caps.add(ModelCapability.EMBEDDING)
        if model_id in chat_ids and model_id in embedding_ids:
            source = _MERGED_SOURCE
            display = chat_ids[model_id]
        elif model_id in chat_ids:
            source = _CHAT_SOURCE
            display = chat_ids[model_id]
        else:
            source = _EMBEDDING_SOURCE
            display = embedding_ids[model_id]
        descriptors.append(
            ProviderModelDescriptor(
                provider_id=provider_id,
                model_id=model_id,
                display_name=display,
                capabilities=frozenset(caps),
                capability_status="verified",
                source=source,
                verified_at=None,
            )
        )
    return tuple(descriptors)
