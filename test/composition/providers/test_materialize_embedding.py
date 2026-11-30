"""Materialize EmbeddingModel from resolved workspace AI profiles (#464)."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest

from domain.providers.credentials import CredentialStatus, WorkspaceCredential
from domain.providers.errors import CredentialNotFoundError, ProfileCredentialError
from domain.providers.profiles import (
    ProfileStatus,
    ResolvedAiProfile,
    WorkspaceAiProfile,
)


@dataclass
class _FakeReveal:
    secret: str | None = "vault-embed-secret"
    error: Exception | None = None
    calls: list[str] | None = None

    def __post_init__(self) -> None:
        self.calls = []

    def reveal_active_secret(self, provider: str) -> str:
        assert self.calls is not None
        self.calls.append(provider)
        if self.error is not None:
            raise self.error
        assert self.secret is not None
        return self.secret


@dataclass
class _RecordingClient:
    documents: list[list[float]]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        assert texts == ["hello"]
        return self.documents

    def embed_query(self, text: str) -> list[float]:
        raise NotImplementedError


def _sql_embedding_profile(**overrides: object) -> ResolvedAiProfile:
    values: dict[str, object] = {
        "purpose": "embedding",
        "provider": "openrouter",
        "model_id": "sql/embed-model",
        "base_url": "https://openrouter.ai/api/v1",
        "credential_id": "cred_1",
        "parameters": {},
        "source": "sql",
    }
    values.update(overrides)
    return ResolvedAiProfile(**values)  # type: ignore[arg-type]


def test_sql_embedding_profile_uses_vault_secret_not_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    from composition.providers.embedding import materialize_embedding_model

    reveal = _FakeReveal(secret="vault-embed-secret")
    client = _RecordingClient(documents=[[0.1, 0.2]])

    model = materialize_embedding_model(
        _sql_embedding_profile(model_id="sql/embed-model"),
        reveal=reveal,
        timeout=5.0,
        client=client,
    )

    assert reveal.calls == ["openrouter"]
    assert list(model.embed_documents(["hello"])) == [[0.1, 0.2]]


def test_sql_embedding_profile_maps_missing_vault_secret_to_typed_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key-MUST-NOT-APPEAR")
    from composition.providers.embedding import materialize_embedding_model

    with pytest.raises(ProfileCredentialError, match="credential") as raised:
        materialize_embedding_model(
            _sql_embedding_profile(),
            reveal=_FakeReveal(
                error=CredentialNotFoundError("active credential not found")
            ),
            timeout=5.0,
        )

    assert "env-key" not in str(raised.value)
    assert "env-key" not in repr(raised.value)
