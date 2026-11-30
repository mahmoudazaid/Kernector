"""Materialize QueryRewriter from resolved workspace AI profiles (#464)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from langchain_core.messages import AIMessage

from domain.providers.errors import CredentialNotFoundError, ProfileCredentialError
from domain.providers.profiles import ResolvedAiProfile


@dataclass
class _FakeReveal:
    secret: str | None = "vault-rewrite-secret"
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


class _FakeModel:
    def __init__(self, content: str) -> None:
        self.content = content

    def invoke(self, _messages: object, **_kwargs: object) -> AIMessage:
        return AIMessage(content=self.content)


def _sql_rewrite_profile(**overrides: object) -> ResolvedAiProfile:
    values: dict[str, object] = {
        "purpose": "rewrite",
        "provider": "openrouter",
        "model_id": "sql/rewrite-model",
        "base_url": "https://openrouter.ai/api/v1",
        "credential_id": "cred_1",
        "parameters": {},
        "source": "sql",
    }
    values.update(overrides)
    return ResolvedAiProfile(**values)  # type: ignore[arg-type]


def test_sql_rewrite_profile_uses_vault_secret_not_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    from composition.providers.rewrite import materialize_query_rewriter

    reveal = _FakeReveal(secret="vault-rewrite-secret")
    rewriter = materialize_query_rewriter(
        _sql_rewrite_profile(),
        reveal=reveal,
        timeout=5.0,
        model=_FakeModel("rewritten query"),
    )

    assert reveal.calls == ["openrouter"]
    assert rewriter.rewrite("original question") == "rewritten query"


def test_sql_rewrite_profile_maps_missing_vault_secret_to_typed_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key-MUST-NOT-APPEAR")
    from composition.providers.rewrite import materialize_query_rewriter

    with pytest.raises(ProfileCredentialError, match="credential") as raised:
        materialize_query_rewriter(
            _sql_rewrite_profile(),
            reveal=_FakeReveal(
                error=CredentialNotFoundError("active credential not found")
            ),
            timeout=5.0,
        )

    assert "env-key" not in str(raised.value)
    assert "env-key" not in repr(raised.value)
