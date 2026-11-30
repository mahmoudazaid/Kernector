"""Build provider adapters from resolved profile fields + injected secrets (#464)."""

from __future__ import annotations

from collections.abc import Mapping

from application.errors import MissingProviderCredentialsError
from domain.errors import UnknownProviderError
from domain.ports import ChatModel, EmbeddingModel
from domain.providers.errors import ProfileCredentialError
from infrastructure.config import (
    AnthropicSettings,
    GeminiSettings,
    OllamaSettings,
    OpenAISettings,
    OpenRouterSettings,
)
from infrastructure.embeddings.gemini import EmbeddingConfigError as GeminiEmbeddingConfigError
from infrastructure.embeddings.gemini import GeminiEmbeddings
from infrastructure.embeddings.openai import EmbeddingConfigError as OpenAIEmbeddingConfigError
from infrastructure.embeddings.openai import OpenAIEmbeddings
from infrastructure.embeddings.openrouter import (
    EmbeddingConfigError as OpenRouterEmbeddingConfigError,
)
from infrastructure.embeddings.openrouter import OpenRouterEmbeddings
from infrastructure.llm.anthropic import AnthropicChat
from infrastructure.llm.anthropic import ChatConfigError as AnthropicChatConfigError
from infrastructure.llm.gemini import ChatConfigError as GeminiChatConfigError
from infrastructure.llm.gemini import GeminiChat
from infrastructure.llm.ollama import (
    OllamaBaseUrlMissingError,
    OllamaChat,
    OllamaConfigError,
    OllamaModelMissingError,
)
from infrastructure.llm.openai import ChatConfigError as OpenAIChatConfigError
from infrastructure.llm.openai import OpenAIChat
from infrastructure.llm.openrouter import ChatConfigError as OpenRouterChatConfigError
from infrastructure.llm.openrouter import OpenRouterChat

_DEFAULT_TIMEOUT = 60.0


def build_chat_adapter(
    *,
    provider: str,
    model_id: str,
    base_url: str | None,
    secret: str | None,
    parameters: Mapping[str, object],
) -> ChatModel:
    """Construct a chat adapter without reading env provider keys."""
    del parameters  # Applied by callers via complete(settings=...); profile params reserved.
    try:
        if provider == "openrouter":
            return OpenRouterChat(
                OpenRouterSettings(
                    api_key=secret,
                    base_url=base_url,
                    model=model_id,
                    models=(model_id,),
                    embedding_model="",
                    rewrite_model=None,
                    timeout=_DEFAULT_TIMEOUT,
                )
            )
        if provider == "ollama":
            return OllamaChat(
                OllamaSettings(
                    base_url=base_url,
                    model=model_id,
                    timeout=_DEFAULT_TIMEOUT,
                )
            )
        if provider == "openai":
            return OpenAIChat(
                OpenAISettings(
                    api_key=secret,
                    model=model_id,
                    embedding_model="",
                    timeout=_DEFAULT_TIMEOUT,
                )
            )
        if provider == "anthropic":
            return AnthropicChat(
                AnthropicSettings(
                    api_key=secret,
                    model=model_id,
                    timeout=_DEFAULT_TIMEOUT,
                )
            )
        if provider == "gemini":
            return GeminiChat(
                GeminiSettings(
                    api_key=secret,
                    model=model_id,
                    embedding_model="",
                    timeout=_DEFAULT_TIMEOUT,
                )
            )
    except (
        OpenRouterChatConfigError,
        OpenAIChatConfigError,
        AnthropicChatConfigError,
        GeminiChatConfigError,
        OllamaBaseUrlMissingError,
        OllamaModelMissingError,
        OllamaConfigError,
    ) as error:
        raise MissingProviderCredentialsError(str(error)) from error
    raise UnknownProviderError("Unknown provider.")


def build_embedding_adapter(
    *,
    provider: str,
    model_id: str,
    base_url: str | None,
    secret: str | None,
    parameters: Mapping[str, object],
) -> EmbeddingModel:
    """Construct an embedding adapter without reading env provider keys."""
    del parameters
    if secret is None or not str(secret).strip():
        raise ProfileCredentialError("credential secret is required")
    try:
        if provider == "openrouter":
            return OpenRouterEmbeddings(
                OpenRouterSettings(
                    api_key=secret,
                    base_url=base_url,
                    model=None,
                    models=(),
                    embedding_model=model_id,
                    rewrite_model=None,
                    timeout=_DEFAULT_TIMEOUT,
                )
            )
        if provider == "openai":
            return OpenAIEmbeddings(
                OpenAISettings(
                    api_key=secret,
                    model=None,
                    embedding_model=model_id,
                    timeout=_DEFAULT_TIMEOUT,
                )
            )
        if provider == "gemini":
            return GeminiEmbeddings(
                GeminiSettings(
                    api_key=secret,
                    model=None,
                    embedding_model=model_id,
                    timeout=_DEFAULT_TIMEOUT,
                )
            )
    except (
        OpenRouterEmbeddingConfigError,
        OpenAIEmbeddingConfigError,
        GeminiEmbeddingConfigError,
    ) as error:
        raise MissingProviderCredentialsError(str(error)) from error
    raise UnknownProviderError("Unknown provider.")
