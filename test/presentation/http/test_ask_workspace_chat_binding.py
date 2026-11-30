"""HTTP ask factory binds chat to the trusted caller workspace (#464)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from domain.auth.principal import Principal
from domain.project.access import ProjectAccessCaller
from presentation.http import deps


def test_ask_factory_resolves_chat_for_trusted_caller_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: dict[str, object] = {}

    def fake_resolve(settings, *, workspace_id, provider=None, model=None, base_url=None):
        recorded["workspace_id"] = workspace_id
        recorded["provider"] = provider
        return MagicMock(name="chat-model")

    monkeypatch.setattr(deps, "resolve_chat_model_for_workspace", fake_resolve)
    monkeypatch.setattr(
        deps,
        "build_tool_augmented_ask",
        lambda *args, **kwargs: MagicMock(name="ask"),
    )

    caller = ProjectAccessCaller(
        principal=Principal(user_id="usr_1", username="tester"),
        workspace_id="ws-trusted",
    )
    factory = deps.get_ask_factory(
        settings=SimpleNamespace(),
        caller=caller,
        vector_store=MagicMock(),
        prompt_repository=MagicMock(),
        short_term_memory=MagicMock(),
        clarification_context_store=MagicMock(),
    )
    factory(None)

    assert recorded["workspace_id"] == "ws-trusted"
