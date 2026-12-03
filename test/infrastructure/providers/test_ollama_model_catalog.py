"""Ollama catalog adapter — tags inventory + /api/show capability evidence (#551)."""

from __future__ import annotations

import json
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


class _RecordingHttp:
    def __init__(self) -> None:
        self.gets: list[dict[str, Any]] = []
        self.posts: list[dict[str, Any]] = []
        self._get_queue: list[_Resp | BaseException] = []
        self._post_by_model: dict[str, _Resp | BaseException] = {}
        self._default_post: _Resp | BaseException | None = None

    def queue_get(self, *items: _Resp | BaseException) -> None:
        self._get_queue.extend(items)

    def set_show(self, model_id: str, item: _Resp | BaseException) -> None:
        self._post_by_model[model_id] = item

    def set_default_show(self, item: _Resp | BaseException) -> None:
        self._default_post = item

    def get(self, url: str, **kwargs: Any) -> _Resp:
        self.gets.append({"url": url, **kwargs})
        if not self._get_queue:
            raise AssertionError(f"unexpected GET {url}")
        item = self._get_queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def post(self, url: str, **kwargs: Any) -> _Resp:
        self.posts.append({"url": url, **kwargs})
        body = kwargs.get("json") or {}
        model_id = body.get("model") if isinstance(body, dict) else None
        item: _Resp | BaseException | None = None
        if isinstance(model_id, str) and model_id in self._post_by_model:
            item = self._post_by_model[model_id]
        elif self._default_post is not None:
            item = self._default_post
        if item is None:
            raise AssertionError(f"unexpected POST {url} body={body!r}")
        if isinstance(item, BaseException):
            raise item
        return item


def _tags(*names: str) -> _Resp:
    return _Resp(payload={"models": [{"name": name} for name in names]})


def _show(*capabilities: str) -> _Resp:
    return _Resp(payload={"capabilities": list(capabilities)})


def _catalog(http: _RecordingHttp) -> OllamaModelCatalog:
    return OllamaModelCatalog(http_get=http.get, http_post=http.post, timeout=1.0)


class _OllamaFixture:
    """Mutates shared transport in place so conformance keeps one catalog ref."""

    def __init__(self) -> None:
        self._http = _RecordingHttp()
        self._catalog = _catalog(self._http)

    def catalog(self) -> OllamaModelCatalog:
        return self._catalog

    def base_url(self) -> str:
        return _BASE

    def api_key(self) -> str | None:
        return _UNUSED_KEY

    def provider_id(self) -> str:
        return "ollama"

    def expect_all_verified(self) -> bool:
        return False

    def expected_exact_ids(self) -> frozenset[str]:
        return frozenset({"llama3.2", "nomic-embed"})

    def _reset_transport(self) -> None:
        self._http.gets.clear()
        self._http.posts.clear()
        self._http._get_queue.clear()
        self._http._post_by_model.clear()
        self._http._default_post = None

    def configure_valid_snapshot(self) -> None:
        self._reset_transport()
        self._http.queue_get(_tags("llama3.2", "nomic-embed"))
        self._http.set_show("llama3.2", _show("completion"))
        self._http.set_show("nomic-embed", _show("embedding"))

    def configure_malformed_top_level(self) -> None:
        self._reset_transport()
        self._http.queue_get(_Resp(status_code=200, text="not-json", payload=None))

    def configure_unavailable(self) -> None:
        self._reset_transport()
        self._http.queue_get(_Resp(status_code=503, text="unavailable"))


def test_ollama_passes_shared_catalog_conformance() -> None:
    assert_provider_model_catalog_conformance(_OllamaFixture())


def test_show_completion_and_embedding_attest_verified_ollama_show() -> None:
    http = _RecordingHttp()
    http.queue_get(_tags("llama3.2", "nomic-embed", "llama3.2"))
    http.set_show("llama3.2", _show("completion", "tools"))
    http.set_show("nomic-embed", _show("embedding"))
    catalog = _catalog(http)
    snapshot = catalog.fetch_snapshot(
        provider_id="ollama", base_url=_BASE, api_key=_UNUSED_KEY
    )
    by_id = {item.model_id: item for item in snapshot}
    assert set(by_id) == {"llama3.2", "nomic-embed"}
    assert by_id["llama3.2"].capabilities == frozenset({ModelCapability.CHAT})
    assert by_id["llama3.2"].capability_status == "verified"
    assert by_id["llama3.2"].source == "ollama:show"
    assert by_id["nomic-embed"].capabilities == frozenset({ModelCapability.EMBEDDING})
    assert by_id["nomic-embed"].capability_status == "verified"
    assert by_id["nomic-embed"].source == "ollama:show"
    assert len(http.gets) == 1
    assert http.gets[0]["url"].rstrip("/").endswith("/api/tags")
    assert len(http.posts) == 2
    posted_models = [
        (call.get("json") or {}).get("model") for call in http.posts
    ]
    assert sorted(posted_models) == ["llama3.2", "nomic-embed"]
    for call in http.posts:
        assert call.get("allow_redirects") is False
        assert "Authorization" not in (call.get("headers") or {})


def test_usable_show_without_recognized_capabilities_is_unverified_ollama_show() -> None:
    http = _RecordingHttp()
    http.queue_get(_tags("vision-only"))
    http.set_show("vision-only", _show("vision", "tools"))
    catalog = _catalog(http)
    snapshot = catalog.fetch_snapshot(
        provider_id="ollama", base_url=_BASE, api_key=None
    )
    assert len(snapshot) == 1
    item = snapshot[0]
    assert item.model_id == "vision-only"
    assert item.capabilities == frozenset()
    assert item.capability_status == "unverified"
    assert item.source == "ollama:show"


def test_per_model_show_failure_is_unverified_ollama_tags_while_others_succeed() -> None:
    http = _RecordingHttp()
    http.queue_get(_tags("llama3.2", "broken"))
    http.set_show("llama3.2", _show("completion"))
    http.set_show("broken", _Resp(status_code=500, text="boom"))
    catalog = _catalog(http)
    snapshot = catalog.fetch_snapshot(
        provider_id="ollama", base_url=_BASE, api_key=None
    )
    by_id = {item.model_id: item for item in snapshot}
    assert by_id["llama3.2"].capability_status == "verified"
    assert by_id["llama3.2"].source == "ollama:show"
    assert by_id["broken"].capabilities == frozenset()
    assert by_id["broken"].capability_status == "unverified"
    assert by_id["broken"].source == "ollama:tags"


def test_all_show_failures_fail_closed_with_typed_error() -> None:
    http = _RecordingHttp()
    http.queue_get(_tags("a", "b"))
    http.set_show("a", _Resp(status_code=503, text="down"))
    http.set_show("b", requests.exceptions.Timeout("timed out"))
    catalog = _catalog(http)
    with pytest.raises(CatalogEndpointError, match="show"):
        catalog.fetch_snapshot(provider_id="ollama", base_url=_BASE, api_key=None)


def test_model_id_heuristics_do_not_attest_embedding() -> None:
    http = _RecordingHttp()
    http.queue_get(_tags("nomic-embed-text", "mxbai-embed-large"))
    http.set_show("nomic-embed-text", _show("completion"))
    http.set_show("mxbai-embed-large", _show())
    catalog = _catalog(http)
    snapshot = catalog.fetch_snapshot(
        provider_id="ollama", base_url=_BASE, api_key=None
    )
    by_id = {item.model_id: item for item in snapshot}
    assert ModelCapability.EMBEDDING not in by_id["nomic-embed-text"].capabilities
    assert by_id["mxbai-embed-large"].capabilities == frozenset()
    assert by_id["mxbai-embed-large"].capability_status == "unverified"


def test_empty_tags_snapshot_fails_closed() -> None:
    http = _RecordingHttp()
    http.queue_get(_Resp(payload={"models": []}))
    catalog = _catalog(http)
    with pytest.raises(CatalogSnapshotError, match="empty"):
        catalog.fetch_snapshot(provider_id="ollama", base_url=_BASE, api_key=None)
    assert http.posts == []


def test_malformed_tags_payload_is_schema_error() -> None:
    http = _RecordingHttp()
    http.queue_get(_Resp(payload={"data": [{"id": "x"}]}))
    catalog = _catalog(http)
    with pytest.raises(CatalogSchemaError):
        catalog.fetch_snapshot(provider_id="ollama", base_url=_BASE, api_key=None)


def test_tags_timeout_is_typed_endpoint_error() -> None:
    http = _RecordingHttp()
    http.queue_get(requests.exceptions.Timeout("timed out"))
    catalog = _catalog(http)
    with pytest.raises(CatalogEndpointError, match="timed out"):
        catalog.fetch_snapshot(provider_id="ollama", base_url=_BASE, api_key=None)


def test_tags_cross_origin_redirect_is_rejected() -> None:
    http = _RecordingHttp()
    http.queue_get(
        _Resp(
            status_code=302,
            headers={"Location": "https://evil.example/api/tags"},
        )
    )
    catalog = _catalog(http)
    with pytest.raises(CatalogEndpointError):
        catalog.fetch_snapshot(
            provider_id="ollama", base_url=_BASE, api_key=_UNUSED_KEY
        )
    assert all("evil.example" not in call["url"] for call in http.gets)


def test_show_follows_same_origin_307_with_body_preserved() -> None:
    posts: list[dict[str, Any]] = []
    state = {"n": 0}

    def http_get(url: str, **kwargs: Any) -> _Resp:
        return _tags("llama3.2")

    def http_post(url: str, **kwargs: Any) -> _Resp:
        posts.append({"url": url, **kwargs})
        state["n"] += 1
        if state["n"] == 1:
            return _Resp(
                status_code=307,
                headers={"Location": f"{_BASE}/api/show?redirected=1"},
            )
        assert kwargs.get("json") == {"model": "llama3.2"}
        return _show("completion")

    catalog = OllamaModelCatalog(
        http_get=http_get, http_post=http_post, timeout=1.0
    )
    snapshot = catalog.fetch_snapshot(
        provider_id="ollama", base_url=_BASE, api_key=None
    )
    assert snapshot[0].capabilities == frozenset({ModelCapability.CHAT})
    assert len(posts) == 2
    assert posts[1]["url"].rstrip("/").endswith("/api/show")
    assert posts[1].get("json") == {"model": "llama3.2"}


def test_show_follows_same_origin_308() -> None:
    posts: list[dict[str, Any]] = []
    state = {"n": 0}

    def http_get(url: str, **kwargs: Any) -> _Resp:
        return _tags("embed")

    def http_post(url: str, **kwargs: Any) -> _Resp:
        posts.append({"url": url, **kwargs})
        state["n"] += 1
        if state["n"] == 1:
            return _Resp(
                status_code=308,
                headers={"Location": f"{_BASE}/api/show"},
            )
        return _show("embedding")

    catalog = OllamaModelCatalog(
        http_get=http_get, http_post=http_post, timeout=1.0
    )
    snapshot = catalog.fetch_snapshot(
        provider_id="ollama", base_url=_BASE, api_key=None
    )
    assert snapshot[0].capabilities == frozenset({ModelCapability.EMBEDDING})
    assert len(posts) == 2


def test_show_rejects_ambiguous_302_redirect() -> None:
    http = _RecordingHttp()
    http.queue_get(_tags("llama3.2"))
    http.set_show(
        "llama3.2",
        _Resp(
            status_code=302,
            headers={"Location": f"{_BASE}/api/show"},
        ),
    )
    catalog = _catalog(http)
    with pytest.raises(CatalogEndpointError, match="show"):
        catalog.fetch_snapshot(provider_id="ollama", base_url=_BASE, api_key=None)
    assert len(http.posts) == 1


def test_show_rejects_ambiguous_301_and_303() -> None:
    for status in (301, 303):
        http = _RecordingHttp()
        http.queue_get(_tags("only"))
        http.set_show(
            "only",
            _Resp(status_code=status, headers={"Location": f"{_BASE}/api/show"}),
        )
        catalog = _catalog(http)
        with pytest.raises(CatalogEndpointError, match="show"):
            catalog.fetch_snapshot(provider_id="ollama", base_url=_BASE, api_key=None)


def test_show_rejects_cross_origin_308() -> None:
    http = _RecordingHttp()
    http.queue_get(_tags("llama3.2"))
    http.set_show(
        "llama3.2",
        _Resp(
            status_code=308,
            headers={"Location": "https://evil.example/api/show"},
        ),
    )
    catalog = _catalog(http)
    with pytest.raises(CatalogEndpointError, match="show"):
        catalog.fetch_snapshot(
            provider_id="ollama", base_url=_BASE, api_key=_UNUSED_KEY
        )
    assert all("evil.example" not in call["url"] for call in http.posts)


def test_show_redirect_chain_is_bounded() -> None:
    posts: list[dict[str, Any]] = []

    def http_get(url: str, **kwargs: Any) -> _Resp:
        return _tags("loop")

    def http_post(url: str, **kwargs: Any) -> _Resp:
        posts.append({"url": url, **kwargs})
        return _Resp(
            status_code=307,
            headers={"Location": f"{_BASE}/api/show?hop={len(posts)}"},
        )

    catalog = OllamaModelCatalog(
        http_get=http_get, http_post=http_post, timeout=1.0
    )
    with pytest.raises(CatalogEndpointError, match="show"):
        catalog.fetch_snapshot(provider_id="ollama", base_url=_BASE, api_key=None)
    assert len(posts) == 4  # initial + 3 followed redirects, then give up


def test_api_key_never_sent_on_tags_or_show() -> None:
    http = _RecordingHttp()
    http.queue_get(_tags("llama3.2"))
    http.set_show("llama3.2", _show("completion"))
    catalog = _catalog(http)
    catalog.fetch_snapshot(
        provider_id="ollama", base_url=_BASE, api_key=_UNUSED_KEY
    )
    for call in http.gets + http.posts:
        headers = call.get("headers") or {}
        assert "Authorization" not in headers
        assert _UNUSED_KEY not in repr(catalog)
        assert _UNUSED_KEY not in str(call)
        assert _UNUSED_KEY not in json.dumps(call.get("json") or {})


def test_errors_are_secret_safe() -> None:
    http = _RecordingHttp()
    http.queue_get(_Resp(status_code=500, text=f"boom {_UNUSED_KEY}"))
    catalog = _catalog(http)
    with pytest.raises(CatalogEndpointError) as raised:
        catalog.fetch_snapshot(
            provider_id="ollama", base_url=_BASE, api_key=_UNUSED_KEY
        )
    assert _UNUSED_KEY not in str(raised.value)
    assert "Authorization" not in str(raised.value)
    assert "Bearer " not in str(raised.value)


def test_both_chat_and_embedding_from_one_show() -> None:
    http = _RecordingHttp()
    http.queue_get(_tags("hybrid"))
    http.set_show("hybrid", _show("completion", "embedding"))
    catalog = _catalog(http)
    snapshot = catalog.fetch_snapshot(
        provider_id="ollama", base_url=_BASE, api_key=None
    )
    assert snapshot[0].capabilities == frozenset(
        {ModelCapability.CHAT, ModelCapability.EMBEDDING}
    )
    assert snapshot[0].source == "ollama:show"
    assert snapshot[0].capability_status == "verified"
