"""Ollama catalog adapter — origin-bound /api/tags snapshot (#549)."""

from __future__ import annotations

from typing import Any

import pytest
import requests

from domain.providers.catalog_errors import (
    CatalogEndpointError,
    CatalogSchemaError,
    CatalogSnapshotError,
)
from domain.providers.model_capabilities import ModelCapability
from infrastructure.providers.ollama_model_catalog import OllamaModelCatalog
from test.infrastructure.providers.provider_model_catalog_conformance import (
    assert_provider_model_catalog_conformance,
)

_BASE = "http://127.0.0.1:11434"
_UNUSED_KEY = "sk-must-never-be-sent"


class _Resp:
    def __init__(
        self,
        *,
        status_code: int = 200,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        text: str = "",
        content: bytes | None = None,
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.text = text
        self.content = content if content is not None else text.encode("utf-8")
        self.url = _BASE

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _RecordingGet:
    def __init__(self, responses: list[_Resp | BaseException]) -> None:
        self.calls: list[dict[str, Any]] = []
        self._responses = list(responses)

    def __call__(self, url: str, **kwargs: Any) -> _Resp:
        self.calls.append({"url": url, **kwargs})
        if not self._responses:
            raise AssertionError(f"unexpected GET {url}")
        item = self._responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class _OllamaFixture:
    def __init__(self) -> None:
        self._mode = "valid"
        self._http = _RecordingGet([])
        self._catalog = OllamaModelCatalog(http_get=self._dispatch, timeout=1.0)

    def catalog(self) -> OllamaModelCatalog:
        return self._catalog

    def base_url(self) -> str:
        return _BASE

    def api_key(self) -> str | None:
        return _UNUSED_KEY

    def provider_id(self) -> str:
        return "ollama"

    def expected_exact_ids(self) -> frozenset[str]:
        return frozenset({"llama3.2", "mistral"})

    def configure_valid_snapshot(self) -> None:
        self._mode = "valid"

    def configure_malformed_top_level(self) -> None:
        self._mode = "malformed"

    def configure_unavailable(self) -> None:
        self._mode = "unavailable"

    def _dispatch(self, url: str, **kwargs: Any) -> _Resp:
        self._http.calls.append({"url": url, **kwargs})
        if self._mode == "unavailable":
            return _Resp(status_code=503, text="unavailable")
        if self._mode == "malformed":
            return _Resp(status_code=200, text="not-json", payload=None)
        return _Resp(
            payload={
                "models": [
                    {"name": "llama3.2"},
                    {"name": "mistral"},
                    {"name": ""},
                    {"name": "  "},
                    {"other": "x"},
                    "skip",
                ]
            }
        )


def test_ollama_passes_shared_catalog_conformance() -> None:
    assert_provider_model_catalog_conformance(_OllamaFixture())


def test_ollama_tags_are_verified_chat_only_with_ollama_tags_source() -> None:
    http = _RecordingGet(
        [_Resp(payload={"models": [{"name": "llama3.2"}, {"name": "nomic"}]})]
    )
    catalog = OllamaModelCatalog(http_get=http, timeout=1.0)
    snapshot = catalog.fetch_snapshot(
        provider_id="ollama",
        base_url=_BASE,
        api_key=_UNUSED_KEY,
    )
    assert {item.model_id for item in snapshot} == {"llama3.2", "nomic"}
    for item in snapshot:
        assert item.capabilities == frozenset({ModelCapability.CHAT})
        assert item.capability_status == "verified"
        assert item.source == "ollama:tags"
        assert ModelCapability.EMBEDDING not in item.capabilities
    assert http.calls[0]["url"].rstrip("/").endswith("/api/tags")
    assert http.calls[0].get("allow_redirects") is False
    assert "Authorization" not in (http.calls[0].get("headers") or {})


def test_empty_tags_snapshot_fails_closed() -> None:
    http = _RecordingGet([_Resp(payload={"models": []})])
    catalog = OllamaModelCatalog(http_get=http, timeout=1.0)
    with pytest.raises(CatalogSnapshotError, match="empty"):
        catalog.fetch_snapshot(
            provider_id="ollama", base_url=_BASE, api_key=None
        )


def test_malformed_tags_payload_is_schema_error() -> None:
    http = _RecordingGet([_Resp(payload={"data": [{"id": "x"}]})])
    catalog = OllamaModelCatalog(http_get=http, timeout=1.0)
    with pytest.raises(CatalogSchemaError):
        catalog.fetch_snapshot(
            provider_id="ollama", base_url=_BASE, api_key=None
        )


def test_timeout_is_typed_endpoint_error() -> None:
    http = _RecordingGet([requests.exceptions.Timeout("timed out")])
    catalog = OllamaModelCatalog(http_get=http, timeout=1.0)
    with pytest.raises(CatalogEndpointError, match="timed out"):
        catalog.fetch_snapshot(
            provider_id="ollama", base_url=_BASE, api_key=None
        )


def test_cross_origin_redirect_is_rejected() -> None:
    http = _RecordingGet(
        [
            _Resp(
                status_code=302,
                headers={"Location": "https://evil.example/api/tags"},
            )
        ]
    )
    catalog = OllamaModelCatalog(http_get=http, timeout=1.0)
    with pytest.raises(CatalogEndpointError):
        catalog.fetch_snapshot(
            provider_id="ollama", base_url=_BASE, api_key=_UNUSED_KEY
        )
    assert all("evil.example" not in call["url"] for call in http.calls)
    for call in http.calls:
        assert "Authorization" not in (call.get("headers") or {})


def test_same_origin_redirect_is_followed_within_bound() -> None:
    http = _RecordingGet(
        [
            _Resp(
                status_code=302,
                headers={"Location": f"{_BASE}/api/tags?redirected=1"},
            ),
            _Resp(payload={"models": [{"name": "llama3.2"}]}),
        ]
    )
    catalog = OllamaModelCatalog(http_get=http, timeout=1.0)
    snapshot = catalog.fetch_snapshot(
        provider_id="ollama", base_url=_BASE, api_key=None
    )
    assert [item.model_id for item in snapshot] == ["llama3.2"]
    assert len(http.calls) == 2
    assert http.calls[0].get("allow_redirects") is False
    assert http.calls[1].get("allow_redirects") is False


def test_same_origin_redirect_loop_stops() -> None:
    class _LoopingGet:
        def __init__(self) -> None:
            self.calls = 0

        def __call__(self, url: str, **kwargs: Any) -> _Resp:
            self.calls += 1
            return _Resp(
                status_code=302,
                headers={"Location": f"{_BASE}/api/tags"},
            )

    http = _LoopingGet()
    catalog = OllamaModelCatalog(http_get=http, timeout=1.0)
    with pytest.raises(CatalogEndpointError):
        catalog.fetch_snapshot(
            provider_id="ollama", base_url=_BASE, api_key=None
        )
    # 1 request + up to 3 same-origin hops.
    assert 2 <= http.calls <= 4


def test_api_key_never_sent_even_when_provided() -> None:
    http = _RecordingGet([_Resp(payload={"models": [{"name": "llama3.2"}]})])
    catalog = OllamaModelCatalog(http_get=http, timeout=1.0)
    catalog.fetch_snapshot(
        provider_id="ollama", base_url=_BASE, api_key=_UNUSED_KEY
    )
    for call in http.calls:
        headers = call.get("headers") or {}
        assert "Authorization" not in headers
        assert _UNUSED_KEY not in repr(catalog)
        assert _UNUSED_KEY not in str(call)


def test_errors_are_secret_safe() -> None:
    http = _RecordingGet([_Resp(status_code=500, text=f"boom {_UNUSED_KEY}")])
    catalog = OllamaModelCatalog(http_get=http, timeout=1.0)
    with pytest.raises(CatalogEndpointError) as raised:
        catalog.fetch_snapshot(
            provider_id="ollama", base_url=_BASE, api_key=_UNUSED_KEY
        )
    assert _UNUSED_KEY not in str(raised.value)
    assert "Authorization" not in str(raised.value)
    assert "Bearer " not in str(raised.value)
