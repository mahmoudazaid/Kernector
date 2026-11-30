"""Materialize ChatModel from resolved workspace AI profiles (#464)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from domain.models import Message
from domain.providers.credentials import CredentialStatus, WorkspaceCredential
from domain.providers.errors import ProfileCredentialError
from domain.providers.profiles import ProfileStatus, ResolvedAiProfile, WorkspaceAiProfile
from infrastructure.config import OpenRouterSettings


@dataclass
class _FakeReveal:
    secret: str | None = "vault-secret-xyz"
    error: Exception | None = None
    calls: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.calls = []

    def reveal_active_secret(self, provider: str) -> str:
        self.calls.append(provider)
        if self.error is not None:
            raise self.error
        assert self.secret is not None
        return self.secret


class _FakeChat:
    def __init__(self, message: AIMessage) -> None:
        self._message = message

    def __call__(self, _prompt_value: object, **_kwargs: object) -> AIMessage:
        return self._message


class _RecordingFactory:
    def __init__(self, chat: _FakeChat) -> None:
        self.config: OpenRouterSettings | None = None
        self._chat = chat

    def __call__(
        self, config: OpenRouterSettings, settings: Mapping[str, object]
    ) -> _FakeChat:
        del settings
        self.config = config
        return self._chat


def _sql_openrouter_profile(**overrides: object) -> ResolvedAiProfile:
    values: dict[str, object] = {
        "purpose": "chat",
        "provider": "openrouter",
        "model_id": "sql/chat-model",
        "base_url": "https://openrouter.ai/api/v1",
        "credential_id": "cred_1",
        "parameters": {},
        "source": "sql",
    }
    values.update(overrides)
    return ResolvedAiProfile(**values)  # type: ignore[arg-type]


def test_sql_chat_profile_uses_vault_secret_not_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key-MUST-NOT-APPEAR")
    from composition.providers.chat import materialize_chat_model

    reveal = _FakeReveal(secret="vault-secret-xyz")
    factory = _RecordingFactory(
        _FakeChat(
            AIMessage(
                content="ok",
                usage_metadata={
                    "input_tokens": 1,
                    "output_tokens": 1,
                    "total_tokens": 2,
                },
            )
        )
    )

    chat = materialize_chat_model(
        _sql_openrouter_profile(),
        reveal=reveal,
        timeout=5.0,
        model_factory=factory,
    )
    result = chat.complete(
        "system",
        (Message(role="user", content="hi"),),
        {},
    )

    assert result.content == "ok"
    assert reveal.calls == ["openrouter"]
    assert factory.config is not None
    assert factory.config.api_key == "vault-secret-xyz"
    assert factory.config.model == "sql/chat-model"
    assert factory.config.base_url == "https://openrouter.ai/api/v1"
    assert "env-key" not in (factory.config.api_key or "")


def test_sql_chat_profile_maps_missing_vault_secret_to_typed_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key-MUST-NOT-APPEAR")
    from composition.providers.chat import materialize_chat_model
    from domain.providers.errors import CredentialNotFoundError

    with pytest.raises(ProfileCredentialError, match="credential") as raised:
        materialize_chat_model(
            _sql_openrouter_profile(),
            reveal=_FakeReveal(error=CredentialNotFoundError("active credential not found")),
            timeout=5.0,
        )

    assert "env-key" not in str(raised.value)
    assert "env-key" not in repr(raised.value)


@dataclass
class _FakeCredentialStore:
    workspace_id: str = "ws-a"
    rows: dict[str, WorkspaceCredential] = field(default_factory=dict)

    def insert_active(self, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def replace_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def rotate_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def disable_active(self, provider: str) -> WorkspaceCredential:  # pragma: no cover
        raise NotImplementedError

    def revoke_active(self, provider: str) -> WorkspaceCredential:  # pragma: no cover
        raise NotImplementedError

    def get_active(self, provider: str) -> WorkspaceCredential | None:
        for row in self.rows.values():
            if row.provider == provider and row.status is CredentialStatus.ACTIVE:
                return row
        return None

    def get(self, credential_id: str) -> WorkspaceCredential | None:
        return self.rows.get(credential_id)

    def list(self) -> tuple[WorkspaceCredential, ...]:
        return tuple(self.rows.values())

    def put(
        self,
        *,
        credential_id: str = "cred_1",
        provider: str = "openrouter",
    ) -> WorkspaceCredential:
        meta = WorkspaceCredential(
            credential_id=credential_id,
            workspace_id=self.workspace_id,
            provider=provider,
            key_hint="hint",
            status=CredentialStatus.ACTIVE,
            encryption_key_version=1,
            created_by="usr_admin",
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        self.rows[credential_id] = meta
        return meta


@dataclass
class _FakeProfileStore:
    workspace_id: str = "ws-a"
    rows: dict[str, WorkspaceAiProfile] = field(default_factory=dict)

    def upsert(self, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def get(self, purpose) -> WorkspaceAiProfile | None:
        return self.rows.get(purpose)

    def get_by_id(self, profile_id: str) -> WorkspaceAiProfile | None:
        for row in self.rows.values():
            if row.profile_id == profile_id:
                return row
        return None

    def list(self) -> tuple[WorkspaceAiProfile, ...]:
        return tuple(self.rows.values())

    def disable(self, purpose) -> WorkspaceAiProfile:  # pragma: no cover
        raise NotImplementedError

    def put_chat(self, *, provider: str = "openrouter", model_id: str = "sql/chat-model") -> WorkspaceAiProfile:
        profile = WorkspaceAiProfile(
            profile_id="prof_1",
            workspace_id=self.workspace_id,
            purpose="chat",
            provider=provider,
            model_id=model_id,
            base_url="https://openrouter.ai/api/v1",
            credential_id="cred_1",
            parameters={},
            status=ProfileStatus.ACTIVE,
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        self.rows["chat"] = profile
        return profile


def _settings_stub() -> SimpleNamespace:
    return SimpleNamespace(
        workspace_ai_env_fallback=False,
        workspace_ai_env_fallback_workspace_id=None,
        openrouter=SimpleNamespace(timeout=5.0),
    )


def test_settings_bound_chat_isolates_by_caller_workspace(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Trusted workspace_id selects that workspace's chat profile (#464 seam 4)."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key-MUST-NOT-APPEAR")
    from composition.providers.chat import build_workspace_chat_model_from_settings
    from infrastructure.providers.secret_crypto import SecretCrypto
    from infrastructure.providers.sql_profiles import SqlProfileStore
    from infrastructure.providers.sql_store import SqlCredentialStore

    catalog = tmp_path / "catalog.sqlite"
    crypto = SecretCrypto(master_key=b"\x55" * 32, key_version=1)
    for workspace_id, model_id, secret in (
        ("ws-a", "model-for-a", "vault-secret-for-a"),
        ("ws-b", "model-for-b", "vault-secret-for-b"),
    ):
        store = SqlCredentialStore(catalog, workspace_id, crypto=crypto)
        store.insert_active(
            credential_id=f"cred_{workspace_id}",
            provider="openrouter",
            plaintext_secret=secret,
            key_hint="hint",
            created_by="usr_admin",
        )
        SqlProfileStore(catalog, workspace_id).upsert(
            profile_id=f"prof_{workspace_id}",
            purpose="chat",
            provider="openrouter",
            model_id=model_id,
            base_url="https://openrouter.ai/api/v1",
            credential_id=f"cred_{workspace_id}",
            parameters={},
            status=ProfileStatus.ACTIVE,
        )

    settings = SimpleNamespace(
        workspace_ai_env_fallback=False,
        workspace_ai_env_fallback_workspace_id=None,
        openrouter=SimpleNamespace(timeout=5.0),
        document_catalog=SimpleNamespace(sql_path=catalog, workspace_id="ws-a"),
        credential_vault=SimpleNamespace(
            master_key=b"\x55" * 32, key_version=1
        ),
    )

    factory_a = _RecordingFactory(
        _FakeChat(
            AIMessage(
                content="a",
                usage_metadata={
                    "input_tokens": 1,
                    "output_tokens": 1,
                    "total_tokens": 2,
                },
            )
        )
    )
    chat_a = build_workspace_chat_model_from_settings(
        settings, workspace_id="ws-a", model_factory=factory_a
    )
    chat_a.complete("system", (Message(role="user", content="hi"),), {})
    assert factory_a.config is not None
    assert factory_a.config.model == "model-for-a"
    assert factory_a.config.api_key == "vault-secret-for-a"

    factory_b = _RecordingFactory(
        _FakeChat(
            AIMessage(
                content="b",
                usage_metadata={
                    "input_tokens": 1,
                    "output_tokens": 1,
                    "total_tokens": 2,
                },
            )
        )
    )
    chat_b = build_workspace_chat_model_from_settings(
        settings, workspace_id="ws-b", model_factory=factory_b
    )
    chat_b.complete("system", (Message(role="user", content="hi"),), {})
    assert factory_b.config is not None
    assert factory_b.config.model == "model-for-b"
    assert factory_b.config.api_key == "vault-secret-for-b"
    assert "env-key" not in (factory_b.config.api_key or "")


def test_workspace_chat_resolves_sql_profile_then_materializes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key-MUST-NOT-APPEAR")
    from composition.providers.chat import build_workspace_chat_model

    credentials = _FakeCredentialStore()
    credentials.put()
    profiles = _FakeProfileStore()
    profiles.put_chat(model_id="workspace/chat-v1")
    reveal = _FakeReveal(secret="vault-secret-xyz")
    factory = _RecordingFactory(
        _FakeChat(
            AIMessage(
                content="workspace-ok",
                usage_metadata={
                    "input_tokens": 1,
                    "output_tokens": 1,
                    "total_tokens": 2,
                },
            )
        )
    )

    chat = build_workspace_chat_model(
        _settings_stub(),
        workspace_id="ws-a",
        profile_store=profiles,
        credential_store=credentials,
        reveal=reveal,
        model_factory=factory,
    )
    result = chat.complete("system", (Message(role="user", content="hi"),), {})

    assert result.content == "workspace-ok"
    assert factory.config is not None
    assert factory.config.model == "workspace/chat-v1"
    assert factory.config.api_key == "vault-secret-xyz"
    assert "env-key" not in (factory.config.api_key or "")
