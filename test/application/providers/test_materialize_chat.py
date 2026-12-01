"""Materialize chat models from resolved workspace AI profiles (#464)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from application.providers.materialize import MaterializeChatModel
from domain.providers.errors import ProfileActivationError, ProfileCredentialError
from domain.providers.profiles import ResolvedAiProfile


@dataclass
class FakeChatModel:
    provider: str
    model_id: str
    base_url: str | None
    secret: str | None
    parameters: dict[str, object]


@dataclass
class RecordingChatFactory:
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(
        self,
        *,
        provider: str,
        model_id: str,
        base_url: str | None,
        secret: str | None,
        parameters: dict[str, object],
    ) -> FakeChatModel:
        self.calls.append(
            {
                "provider": provider,
                "model_id": model_id,
                "base_url": base_url,
                "secret": secret,
                "parameters": dict(parameters),
            }
        )
        return FakeChatModel(provider, model_id, base_url, secret, dict(parameters))


def _sql_chat(**overrides: object) -> ResolvedAiProfile:
    payload: dict[str, object] = {
        "purpose": "chat",
        "provider": "openrouter",
        "model_id": "openai/gpt-4.1-mini",
        "base_url": "https://openrouter.ai/api/v1",
        "credential_id": "cred_1",
        "parameters": {"temperature": 0.2},
        "source": "sql",
    }
    payload.update(overrides)
    return ResolvedAiProfile(**payload)  # type: ignore[arg-type]


def test_materialize_chat_builds_from_resolved_profile_and_secret() -> None:
    factory = RecordingChatFactory()
    model = MaterializeChatModel(factory).execute(
        _sql_chat(), secret="vault-secret-value"
    )
    assert isinstance(model, FakeChatModel)
    assert model.secret == "vault-secret-value"
    assert factory.calls == [
        {
            "provider": "openrouter",
            "model_id": "openai/gpt-4.1-mini",
            "base_url": "https://openrouter.ai/api/v1",
            "secret": "vault-secret-value",
            "parameters": {"temperature": 0.2},
        }
    ]


def test_materialize_chat_rejects_non_chat_purpose() -> None:
    with pytest.raises(ProfileActivationError, match="purpose"):
        MaterializeChatModel(RecordingChatFactory()).execute(
            _sql_chat(purpose="embedding"),
            secret="secret",
        )


def test_materialize_chat_requires_secret_when_credential_id_present() -> None:
    with pytest.raises(ProfileCredentialError):
        MaterializeChatModel(RecordingChatFactory()).execute(
            _sql_chat(), secret=None
        )


def test_materialize_chat_rejects_secret_for_credentialless_provider() -> None:
    with pytest.raises(ProfileCredentialError):
        MaterializeChatModel(RecordingChatFactory()).execute(
            _sql_chat(
                provider="ollama",
                credential_id=None,
                base_url="http://127.0.0.1:11434",
            ),
            secret="should-not-be-used",
        )


def test_materialize_chat_allows_credentialless_without_secret() -> None:
    factory = RecordingChatFactory()
    model = MaterializeChatModel(factory).execute(
        _sql_chat(
            provider="ollama",
            credential_id=None,
            base_url="http://127.0.0.1:11434",
            model_id="llama3.2",
            parameters={},
        ),
        secret=None,
    )
    assert model.secret is None
    assert factory.calls[0]["provider"] == "ollama"


def test_materialize_chat_error_messages_exclude_secret() -> None:
    secret = "super-secret-api-key-xyz"
    with pytest.raises(ProfileCredentialError) as raised:
        MaterializeChatModel(RecordingChatFactory()).execute(
            _sql_chat(), secret=None
        )
    assert secret not in str(raised.value)
    assert secret not in repr(raised.value)
