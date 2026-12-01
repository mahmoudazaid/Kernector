"""Origin-bound AI connection probes — detection and model discovery."""

from __future__ import annotations

from typing import Any

import pytest
import requests

from infrastructure.llm.ai_connection_probes import (
    AiConnectionDetector,
    AiConnectionDiscoverer,
    DETECT_PROBE_TIMEOUT,
)


class _Resp:
    def __init__(
        self,
        *,
        status_code: int = 200,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        text: str = "",
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.text = text
        self.url = "https://example.test"

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)

    def json(self) -> dict[str, Any]:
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


def test_detect_ollama_from_native_tags_without_sending_api_key() -> None:
    http = _RecordingGet(
        [
            _Resp(
                payload={
                    "models": [
                        {"name": "llama3.2"},
                        {"name": "nomic-embed-text"},
                    ]
                }
            ),
            _Resp(status_code=404, payload={"error": "not found"}),
        ]
    )
    detected = AiConnectionDetector(http_get=http, timeout=DETECT_PROBE_TIMEOUT).detect(
        base_url="http://localhost:11434",
        api_key="test-api-key-unused",
    )
    assert detected == "ollama"
    assert http.calls[0]["url"].endswith("/api/tags")
    assert "Authorization" not in (http.calls[0].get("headers") or {})
    assert http.calls[0].get("allow_redirects") is False
    # OpenRouter probe may run on the same origin but must not send the key
    # unless required; Ollama path never attaches Authorization.
    for call in http.calls:
        assert "Authorization" not in (call.get("headers") or {})


def test_detect_openrouter_from_models_metadata_on_same_origin() -> None:
    openrouter_payload = {
        "object": "list",
        "data": [
            {"id": "openai/gpt-4o-mini", "object": "model"},
            {"id": "openai/text-embedding-3-small", "object": "model"},
        ],
    }
    http = _RecordingGet(
        [
            _Resp(status_code=404, payload={"error": "not found"}),
            _Resp(status_code=401, payload={"error": "auth"}),
            _Resp(payload=openrouter_payload),
        ]
    )
    key = "test-openrouter-key"
    detected = AiConnectionDetector(http_get=http, timeout=1.0).detect(
        base_url="https://openrouter.ai/api/v1",
        api_key=key,
    )
    assert detected == "openrouter"
    assert http.calls[2]["url"] == "https://openrouter.ai/api/v1/models"
    assert http.calls[2]["headers"]["Authorization"] == f"Bearer {key}"
    assert key not in str(detected)


def test_same_origin_redirect_loop_stops_without_recursion_error() -> None:
    class _LoopingGet:
        def __init__(self) -> None:
            self.calls = 0

        def __call__(self, url: str, **kwargs: Any) -> _Resp:
            self.calls += 1
            return _Resp(
                status_code=302,
                headers={"Location": "https://openrouter.ai/api/v1/models"},
            )

    http = _LoopingGet()
    detected = AiConnectionDetector(http_get=http, timeout=1.0).detect(
        base_url="https://openrouter.ai/api/v1",
        api_key="test-api-key",
    )
    assert detected is None
    # detect() probes ollama + openrouter anon + openrouter authed; each probe
    # may spend 1 request + up to 3 same-origin hops, then stop (no RecursionError).
    assert 4 <= http.calls <= 12


def test_api_key_not_forwarded_on_cross_origin_redirect() -> None:
    http = _RecordingGet(
        [
            _Resp(status_code=404, payload={}),
            _Resp(status_code=401, payload={}),
            _Resp(
                status_code=302,
                headers={"Location": "https://evil.example/models"},
            ),
        ]
    )
    key = "test-api-key-must-not-leak"
    detected = AiConnectionDetector(http_get=http, timeout=1.0).detect(
        base_url="https://openrouter.ai/api/v1",
        api_key=key,
    )
    assert detected is None
    for call in http.calls:
        assert "evil.example" not in call["url"]


def test_detection_does_not_use_key_prefix_when_service_unknown() -> None:
    http = _RecordingGet(
        [
            _Resp(status_code=404, payload={}),
            _Resp(status_code=404, payload={}),
            _Resp(status_code=404, payload={}),
        ]
    )
    detected = AiConnectionDetector(http_get=http, timeout=1.0).detect(
        base_url="https://example.com/v1",
        api_key="test-key-looks-openrouter",
    )
    assert detected is None


def test_ambiguous_when_both_ollama_and_openrouter_match() -> None:
    http = _RecordingGet(
        [
            _Resp(payload={"models": [{"name": "llama3.2"}]}),
            _Resp(
                payload={
                    "data": [{"id": "openai/gpt-4o-mini", "object": "model"}]
                }
            ),
        ]
    )
    detected = AiConnectionDetector(http_get=http, timeout=1.0).detect(
        base_url="https://dual.example/v1",
        api_key="test-api-key",
    )
    assert detected is None
    # Key must not be sent when anonymous probes already proved ambiguity.
    for call in http.calls:
        assert "Authorization" not in (call.get("headers") or {})


def test_discover_openrouter_models_through_adapter() -> None:
    http = _RecordingGet(
        [
            _Resp(
                payload={
                    "data": [
                        {"id": "openai/gpt-4o-mini"},
                        {"id": "openai/text-embedding-3-small"},
                    ]
                }
            )
        ]
    )
    models = AiConnectionDiscoverer(http_get=http, timeout=1.0).discover(
        provider="openrouter",
        base_url="https://openrouter.ai/api/v1",
        api_key="test-api-key",
    )
    assert models == [
        "openai/gpt-4o-mini",
        "openai/text-embedding-3-small",
    ]


def test_discover_ollama_models_through_adapter() -> None:
    http = _RecordingGet(
        [_Resp(payload={"models": [{"name": "llama3.2"}, {"name": "mistral"}]})]
    )
    models = AiConnectionDiscoverer(http_get=http, timeout=1.0).discover(
        provider="ollama",
        base_url="http://127.0.0.1:11434",
        api_key=None,
    )
    assert models == ["llama3.2", "mistral"]
    assert "Authorization" not in (http.calls[0].get("headers") or {})
