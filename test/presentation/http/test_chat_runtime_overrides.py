"""ChatRuntimeRequest model-selection fields are rejected after #464."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from presentation.http.deps import reject_client_model_overrides
from presentation.http.schemas import ChatRuntimeRequest


def test_rejects_provider_override() -> None:
    with pytest.raises(HTTPException) as raised:
        reject_client_model_overrides(
            ChatRuntimeRequest(provider="openrouter")
        )
    assert raised.value.status_code == 400
    assert "provider" in str(raised.value.detail).lower()


def test_rejects_model_override() -> None:
    with pytest.raises(HTTPException) as raised:
        reject_client_model_overrides(ChatRuntimeRequest(model="x"))
    assert raised.value.status_code == 400


def test_rejects_ollama_base_url_override() -> None:
    with pytest.raises(HTTPException) as raised:
        reject_client_model_overrides(
            ChatRuntimeRequest(ollama_base_url="http://127.0.0.1:11434")
        )
    assert raised.value.status_code == 400


def test_allows_response_style_and_settings() -> None:
    reject_client_model_overrides(
        ChatRuntimeRequest(response_style="concise", settings={"temperature": 0.1})
    )
    reject_client_model_overrides(None)
