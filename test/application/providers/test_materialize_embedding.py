"""Materialize embedding models from resolved workspace AI profiles (#464)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from application.providers.materialize import MaterializeEmbeddingModel
from domain.providers.errors import ProfileActivationError, ProfileCredentialError
from domain.providers.profiles import ResolvedAiProfile


@dataclass
class FakeEmbedding:
    provider: str
    model_id: str
    secret: str | None


@dataclass
class RecordingFactory:
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(
        self,
        *,
        provider: str,
        model_id: str,
        base_url: str | None,
        secret: str | None,
        parameters: dict[str, object],
    ) -> FakeEmbedding:
        self.calls.append(
            {
                "provider": provider,
                "model_id": model_id,
                "secret": secret,
            }
        )
        return FakeEmbedding(provider, model_id, secret)


def _embedding(**overrides: object) -> ResolvedAiProfile:
    payload: dict[str, object] = {
        "purpose": "embedding",
        "provider": "openrouter",
        "model_id": "qwen/qwen3-embedding-8b",
        "base_url": "https://openrouter.ai/api/v1",
        "credential_id": "cred_1",
        "parameters": {},
        "source": "sql",
    }
    payload.update(overrides)
    return ResolvedAiProfile(**payload)  # type: ignore[arg-type]


def test_materialize_embedding_builds_from_profile_and_secret() -> None:
    factory = RecordingFactory()
    model = MaterializeEmbeddingModel(factory).execute(
        _embedding(), secret="vault-secret"
    )
    assert model.secret == "vault-secret"
    assert factory.calls[0]["model_id"] == "qwen/qwen3-embedding-8b"


def test_materialize_embedding_rejects_chat_purpose() -> None:
    with pytest.raises(ProfileActivationError):
        MaterializeEmbeddingModel(RecordingFactory()).execute(
            _embedding(purpose="chat"), secret="x"
        )


def test_materialize_embedding_requires_secret() -> None:
    with pytest.raises(ProfileCredentialError):
        MaterializeEmbeddingModel(RecordingFactory()).execute(
            _embedding(), secret=None
        )
