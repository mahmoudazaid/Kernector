"""WORKSPACE_AI_ENV_FALLBACK settings parsing (#463)."""

from __future__ import annotations

import pytest

from infrastructure.config import load_settings


@pytest.mark.parametrize("raw", [None, "0", "false", "FALSE", "False"])
def test_fallback_disabled_values(
    monkeypatch: pytest.MonkeyPatch, raw: str | None
) -> None:
    monkeypatch.delenv("WORKSPACE_AI_ENV_FALLBACK", raising=False)
    monkeypatch.delenv("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", raising=False)
    if raw is not None:
        monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK", raw)
    settings = load_settings()
    assert settings.workspace_ai_env_fallback is False
    assert settings.workspace_ai_env_fallback_workspace_id is None


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", "True"])
def test_fallback_enabled_requires_workspace_id(
    monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK", raw)
    monkeypatch.delenv("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", raising=False)
    with pytest.raises(ValueError, match="WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID"):
        load_settings()
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", "ws-dev")
    settings = load_settings()
    assert settings.workspace_ai_env_fallback is True
    assert settings.workspace_ai_env_fallback_workspace_id == "ws-dev"


def test_fallback_rejects_unsupported_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK", "yes")
    with pytest.raises(ValueError, match="WORKSPACE_AI_ENV_FALLBACK"):
        load_settings()


def test_fallback_workspace_id_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK", "1")
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", "bad id")
    with pytest.raises(ValueError, match="workspace_id"):
        load_settings()


def test_fallback_workspace_id_stripped_when_disabled_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK", "0")
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", "  ws-trim  ")
    settings = load_settings()
    assert settings.workspace_ai_env_fallback is False
    assert settings.workspace_ai_env_fallback_workspace_id == "ws-trim"
