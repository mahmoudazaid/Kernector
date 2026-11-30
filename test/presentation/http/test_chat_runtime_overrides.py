"""ChatRuntimeRequest model-selection fields are ignored after #464."""

from __future__ import annotations

from presentation.http.deps import ignore_client_model_overrides
from presentation.http.schemas import ChatRuntimeRequest


def test_ignores_provider_model_and_base_url_overrides() -> None:
    ignore_client_model_overrides(
        ChatRuntimeRequest(
            provider="openrouter",
            model="openai/gpt-4.1-mini",
            ollama_base_url="http://127.0.0.1:11434",
            response_style="concise",
            settings={"temperature": 0.1},
        )
    )


def test_allows_none_runtime() -> None:
    ignore_client_model_overrides(None)
