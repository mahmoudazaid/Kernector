"""Workspace AI runtime memoizes chat models; historical ResolveWorkspaceAiProfile wiring.

Primary runtime wiring now inherits deployment System AI (#521); these tests keep
covering WorkspaceAiRuntime materialization with an injected purpose resolver.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from application.providers.materialize import MaterializeChatModel
from application.providers.profiles import ResolveWorkspaceAiProfile
from composition.providers.runtime import (
    EnvAiSecretSource,
    WorkspaceAiRuntime,
)
from domain.providers.credentials import CredentialStatus, WorkspaceCredential
from domain.providers.errors import (
    ProfileActivationError,
    ProfileCredentialError,
    ProfileNotFoundError,
)
from domain.providers.profiles import (
    ProfileStatus,
    ResolvedAiProfile,
    WorkspaceAiProfile,
)
from test.application.providers.test_profiles import (
    FakeCredentialStore,
    FakeProfileStore,
)


@dataclass
class FakeChatModel:
    label: str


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
    ) -> FakeChatModel:
        self.calls.append(
            {
                "provider": provider,
                "model_id": model_id,
                "secret": secret,
            }
        )
        return FakeChatModel(f"{provider}:{model_id}")


@dataclass
class FakeReveal:
    secrets: dict[str, str] = field(default_factory=dict)
    calls: list[tuple[str, str]] = field(default_factory=list)

    def reveal_credential(
        self, credential_id: str, *, expected_provider: str
    ) -> str:
        self.calls.append((credential_id, expected_provider))
        if credential_id not in self.secrets:
            raise ProfileCredentialError("credential not found")
        return self.secrets[credential_id]


@dataclass
class FakeEnvSecrets:
    secrets: dict[str, str] = field(default_factory=dict)
    workspace_id: str = "ws-a"
    allowed_workspace_id: str = "ws-a"
    calls: list[str] = field(default_factory=list)

    def secret_for(self, provider: str, *, workspace_id: str) -> str:
        self.calls.append(provider)
        if workspace_id != self.allowed_workspace_id:
            raise ProfileCredentialError("env secret fallback workspace mismatch")
        if provider not in self.secrets:
            raise ProfileCredentialError("env secret not configured")
        return self.secrets[provider]


def _put_sql_chat(
    profiles: FakeProfileStore,
    credentials: FakeCredentialStore,
    *,
    credential_id: str = "cred_1",
) -> None:
    credentials.put(credential_id=credential_id, provider="openrouter")
    profiles.upsert(
        profile_id="prof_1",
        purpose="chat",
        provider="openrouter",
        model_id="openai/gpt-4.1-mini",
        base_url="https://openrouter.ai/api/v1",
        credential_id=credential_id,
        parameters={},
        status=ProfileStatus.ACTIVE,
    )


def _runtime(
    *,
    workspace_id: str = "ws-a",
    profiles: FakeProfileStore | None = None,
    credentials: FakeCredentialStore | None = None,
    reveal: FakeReveal | None = None,
    env_secrets: FakeEnvSecrets | None = None,
    factory: RecordingFactory | None = None,
    env_fallback_enabled: bool = False,
    env_fallback_workspace_id: str | None = None,
    env_fallback=None,
) -> tuple[WorkspaceAiRuntime, RecordingFactory, FakeReveal]:
    profiles = profiles or FakeProfileStore(workspace_id=workspace_id)
    credentials = credentials or FakeCredentialStore(workspace_id=workspace_id)
    reveal = reveal or FakeReveal()
    factory = factory or RecordingFactory()
    resolve = ResolveWorkspaceAiProfile(
        profile_store=profiles,
        credential_store=credentials,
        workspace_id=workspace_id,
        env_fallback_enabled=env_fallback_enabled,
        env_fallback_workspace_id=env_fallback_workspace_id,
        env_fallback=env_fallback,
    )
    runtime = WorkspaceAiRuntime(
        workspace_id=workspace_id,
        resolve=resolve,
        reveal=reveal,
        env_secrets=env_secrets,
        materialize_chat=MaterializeChatModel(factory),
    )
    return runtime, factory, reveal


def test_sql_chat_profile_reveals_exact_credential_and_builds_once() -> None:
    profiles = FakeProfileStore()
    credentials = FakeCredentialStore()
    _put_sql_chat(profiles, credentials)
    reveal = FakeReveal(secrets={"cred_1": "vault-secret"})
    runtime, factory, reveal = _runtime(
        profiles=profiles, credentials=credentials, reveal=reveal
    )
    first = runtime.chat_model()
    second = runtime.chat_model()
    assert first is second
    assert factory.calls == [
        {
            "provider": "openrouter",
            "model_id": "openai/gpt-4.1-mini",
            "secret": "vault-secret",
        }
    ]
    assert reveal.calls == [("cred_1", "openrouter")]


def test_env_profile_uses_composition_secret_source_not_reveal() -> None:
    from application.providers.profiles import EnvAiFallbackView

    env = EnvAiFallbackView(
        llm_provider="openrouter",
        openrouter_model="openai/gpt-4.1-mini",
        openrouter_base_url="https://openrouter.ai/api/v1",
    )
    env_secrets = FakeEnvSecrets(secrets={"openrouter": "env-api-key"})
    runtime, factory, reveal = _runtime(
        env_fallback_enabled=True,
        env_fallback_workspace_id="ws-a",
        env_fallback=env,
        env_secrets=env_secrets,
    )
    model = runtime.chat_model()
    assert model.label == "openrouter:openai/gpt-4.1-mini"
    assert reveal.calls == []
    assert env_secrets.calls == ["openrouter"]
    assert factory.calls[0]["secret"] == "env-api-key"


def test_inactive_sql_profile_does_not_fall_back_to_env() -> None:
    from application.providers.profiles import EnvAiFallbackView

    profiles = FakeProfileStore()
    credentials = FakeCredentialStore()
    credentials.put(credential_id="cred_1", provider="openrouter")
    profiles.upsert(
        profile_id="prof_1",
        purpose="chat",
        provider="openrouter",
        model_id="openai/gpt-4.1-mini",
        base_url="https://openrouter.ai/api/v1",
        credential_id="cred_1",
        parameters={},
        status=ProfileStatus.DISABLED,
    )
    env = EnvAiFallbackView(
        llm_provider="openrouter",
        openrouter_model="openai/gpt-4.1-mini",
        openrouter_base_url="https://openrouter.ai/api/v1",
    )
    runtime, factory, _ = _runtime(
        profiles=profiles,
        credentials=credentials,
        env_fallback_enabled=True,
        env_fallback_workspace_id="ws-a",
        env_fallback=env,
        env_secrets=FakeEnvSecrets(secrets={"openrouter": "env-api-key"}),
    )
    with pytest.raises(ProfileActivationError):
        runtime.chat_model()
    assert factory.calls == []


def test_missing_sql_falls_back_only_when_enabled() -> None:
    with pytest.raises(ProfileNotFoundError):
        _runtime()[0].chat_model()


def test_env_secret_source_settings_adapter() -> None:
    source = EnvAiSecretSource(
        workspace_id="ws-dev",
        allowed_workspace_id="ws-dev",
        openrouter_api_key="or-key",
        openai_api_key="oa-key",
        anthropic_api_key="an-key",
        gemini_api_key="ge-key",
    )
    assert source.secret_for("openrouter", workspace_id="ws-dev") == "or-key"
    with pytest.raises(ProfileCredentialError):
        source.secret_for("openrouter", workspace_id="ws-other")
    with pytest.raises(ProfileCredentialError):
        EnvAiSecretSource(
            workspace_id="ws-dev",
            allowed_workspace_id="ws-dev",
            openrouter_api_key=None,
        ).secret_for("openrouter", workspace_id="ws-dev")
