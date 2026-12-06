"""WORKSPACE_AI_ENV_FALLBACK is ignored after #531 cutover (stale env is safe)."""

from __future__ import annotations

import pytest

from infrastructure.config import load_settings


@pytest.mark.parametrize(
    "raw",
    [None, "0", "false", "1", "true", "TRUE", "yes", "maybe"],
)
def test_stale_fallback_flag_is_ignored(
    monkeypatch: pytest.MonkeyPatch, raw: str | None
) -> None:
    monkeypatch.delenv("WORKSPACE_AI_ENV_FALLBACK", raising=False)
    monkeypatch.delenv("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", raising=False)
    if raw is not None:
        monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK", raw)
        monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", "ws-dev")
    settings = load_settings()
    assert settings.workspace_ai_env_fallback is False
    assert settings.workspace_ai_env_fallback_workspace_id is None


def test_enabled_style_legacy_env_still_boots(monkeypatch: pytest.MonkeyPatch) -> None:
    """Existing .env with fallback=1 must not block upgrades (#531)."""
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK", "1")
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", "ws-dev")
    settings = load_settings()
    assert settings.workspace_ai_env_fallback is False
    assert settings.workspace_ai_env_fallback_workspace_id is None


def test_invalid_fallback_workspace_id_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK", "1")
    monkeypatch.setenv("WORKSPACE_AI_ENV_FALLBACK_WORKSPACE_ID", "bad id")
    settings = load_settings()
    assert settings.workspace_ai_env_fallback is False
    assert settings.workspace_ai_env_fallback_workspace_id is None
