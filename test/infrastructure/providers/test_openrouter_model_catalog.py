"""OpenRouter catalog adapter — complete-snapshot fixtures (#533)."""

from __future__ import annotations

import json
from typing import Any, Callable

import httpx
import pytest

from domain.providers.catalog_errors import (
    CatalogEndpointError,
    CatalogSchemaError,
    CatalogSnapshotError,
)
from domain.providers.model_capabilities import ModelCapability
from infrastructure.providers.openrouter_model_catalog import OpenRouterModelCatalog
from test.infrastructure.providers.provider_model_catalog_conformance import (
    assert_provider_model_catalog_conformance,
)

_BASE = "https://openrouter.test/api/v1"
_KEY = "sk-test-openrouter-secret"


def _json_response(payload: Any, *, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status,
        headers={"content-type": "application/json"},
        content=json.dumps(payload).encode("utf-8"),
    )


class _OpenRouterFixture:
    def __init__(self) -> None:
        self._mode = "valid"
        self._handler: Callable[[httpx.Request], httpx.Response] | None = None
        self._catalog = OpenRouterModelCatalog(
            transport=httpx.MockTransport(self._dispatch)
        )

    def catalog(self) -> OpenRouterModelCatalog:
        return self._catalog

    def base_url(self) -> str:
        return _BASE

    def api_key(self) -> str | None:
        return _KEY

    def provider_id(self) -> str:
        return "openrouter"

    def expected_exact_ids(self) -> frozenset[str]:
        return frozenset(
            {
                "openai/gpt-4o",
                "openai/text-embedding-3-small",
                "dual/model",
            }
        )

    def configure_valid_snapshot(self) -> None:
        self._mode = "valid"

    def configure_malformed_top_level(self) -> None:
        self._mode = "malformed"

    def configure_unavailable(self) -> None:
        self._mode = "unavailable"

    def _dispatch(self, request: httpx.Request) -> httpx.Response:
        if self._handler is not None:
            return self._handler(request)
        path = request.url.path
        query = str(request.url.query)
        if self._mode == "unavailable":
            return httpx.Response(503, text="unavailable")
        if self._mode == "malformed":
            return httpx.Response(200, content=b"not-json")
        if path.endswith("/models") and "output_modalities=text" in query:
            return _json_response(
                {
                    "data": [
                        {"id": "openai/gpt-4o", "name": "GPT-4o"},
                        {"id": "dual/model", "name": "Dual"},
                        {"id": "", "name": "bad"},
                        {"name": "missing-id"},
                        "skip-me",
                    ]
                }
            )
        if path.endswith("/embeddings/models"):
            return _json_response(
                {
                    "data": [
                        {
                            "id": "openai/text-embedding-3-small",
                            "name": "text-embedding-3-small",
                        },
                        {"id": "dual/model", "name": "Dual Embed"},
                    ]
                }
            )
        return httpx.Response(404, text="missing")


def test_openrouter_passes_shared_catalog_conformance() -> None:
    assert_provider_model_catalog_conformance(_OpenRouterFixture())


def test_openrouter_merges_chat_only_embedding_only_and_both() -> None:
    fixture = _OpenRouterFixture()
    snapshot = fixture.catalog().fetch_snapshot(
        provider_id="openrouter",
        base_url=_BASE,
        api_key=_KEY,
    )
    by_id = {item.model_id: item for item in snapshot}
    assert by_id["openai/gpt-4o"].capabilities == frozenset({ModelCapability.CHAT})
    assert by_id["openai/gpt-4o"].source == "openrouter:models"
    assert by_id["openai/text-embedding-3-small"].capabilities == frozenset(
        {ModelCapability.EMBEDDING}
    )
    assert by_id["openai/text-embedding-3-small"].source == "openrouter:embeddings"
    assert by_id["dual/model"].capabilities == frozenset(
        {ModelCapability.CHAT, ModelCapability.EMBEDDING}
    )
    assert by_id["dual/model"].source == "openrouter:models+embeddings"


def test_openrouter_deduplicates_exact_model_ids() -> None:
    fixture = _OpenRouterFixture()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/models"):
            return _json_response(
                {
                    "data": [
                        {"id": "same/id", "name": "A"},
                        {"id": "same/id", "name": "B"},
                    ]
                }
            )
        return _json_response({"data": [{"id": "same/id", "name": "C"}]})

    fixture._handler = handler
    snapshot = fixture.catalog().fetch_snapshot(
        provider_id="openrouter", base_url=_BASE, api_key=_KEY
    )
    assert len(snapshot) == 1
    assert snapshot[0].model_id == "same/id"
    assert ModelCapability.CHAT in snapshot[0].capabilities
    assert ModelCapability.EMBEDDING in snapshot[0].capabilities


def test_one_endpoint_failure_fails_closed() -> None:
    fixture = _OpenRouterFixture()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/embeddings/models"):
            return httpx.Response(500, text="boom")
        return _json_response({"data": [{"id": "openai/gpt-4o", "name": "GPT-4o"}]})

    fixture._handler = handler
    with pytest.raises(CatalogEndpointError):
        fixture.catalog().fetch_snapshot(
            provider_id="openrouter", base_url=_BASE, api_key=_KEY
        )


def test_missing_data_array_is_schema_error() -> None:
    fixture = _OpenRouterFixture()

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response({"models": []})

    fixture._handler = handler
    with pytest.raises(CatalogSchemaError):
        fixture.catalog().fetch_snapshot(
            provider_id="openrouter", base_url=_BASE, api_key=_KEY
        )


def test_empty_usable_snapshot_fails_closed() -> None:
    fixture = _OpenRouterFixture()

    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response({"data": [{"id": ""}, {"name": "x"}, "bad"]})

    fixture._handler = handler
    with pytest.raises(CatalogSnapshotError, match="empty"):
        fixture.catalog().fetch_snapshot(
            provider_id="openrouter", base_url=_BASE, api_key=_KEY
        )


def test_timeout_is_typed_endpoint_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("slow", request=request)

    catalog = OpenRouterModelCatalog(transport=httpx.MockTransport(handler))
    with pytest.raises(CatalogEndpointError, match="timed out"):
        catalog.fetch_snapshot(provider_id="openrouter", base_url=_BASE, api_key=_KEY)


def test_redirect_without_final_success_fails_closed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "/elsewhere"})

    catalog = OpenRouterModelCatalog(transport=httpx.MockTransport(handler))
    with pytest.raises(CatalogEndpointError):
        catalog.fetch_snapshot(provider_id="openrouter", base_url=_BASE, api_key=_KEY)


def test_errors_never_include_credentials() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="unauthorized")

    catalog = OpenRouterModelCatalog(transport=httpx.MockTransport(handler))
    with pytest.raises(CatalogEndpointError) as raised:
        catalog.fetch_snapshot(provider_id="openrouter", base_url=_BASE, api_key=_KEY)
    assert _KEY not in str(raised.value)
    assert _KEY not in repr(raised.value)
