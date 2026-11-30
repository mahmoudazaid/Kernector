"""Activate and resolve workspace AI profiles (#463)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import pytest

from application.providers.profiles import (
    ActivateWorkspaceAiProfile,
    ActivateWorkspaceAiProfileRequest,
    EnvAiFallbackView,
    ResolveWorkspaceAiProfile,
)
from domain.providers.credentials import CredentialStatus, WorkspaceCredential
from domain.providers.errors import (
    ProfileActivationError,
    ProfileCredentialError,
    ProfileNotFoundError,
    ProfileValidationError,
)
from domain.providers.profiles import ProfileStatus, WorkspaceAiProfile


@dataclass
class FakeCredentialStore:
    workspace_id: str = "ws-a"
    rows: dict[str, WorkspaceCredential] = field(default_factory=dict)

    def insert_active(self, **kwargs):  # pragma: no cover - unused in these tests
        raise NotImplementedError

    def replace_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def rotate_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def disable_active(self, provider: str) -> WorkspaceCredential:
        active = self.get_active(provider)
        assert active is not None
        updated = replace(active, status=CredentialStatus.DISABLED)
        self.rows[active.credential_id] = updated
        return updated

    def revoke_active(self, provider: str) -> WorkspaceCredential:
        active = self.get_active(provider)
        assert active is not None
        updated = replace(active, status=CredentialStatus.REVOKED)
        self.rows[active.credential_id] = updated
        return updated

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
        status: CredentialStatus = CredentialStatus.ACTIVE,
    ) -> WorkspaceCredential:
        meta = WorkspaceCredential(
            credential_id=credential_id,
            workspace_id=self.workspace_id,
            provider=provider,
            key_hint="hint",
            status=status,
            encryption_key_version=1,
            created_by="usr_admin",
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        self.rows[credential_id] = meta
        return meta


@dataclass
class FakeProfileStore:
    workspace_id: str = "ws-a"
    rows: dict[str, WorkspaceAiProfile] = field(default_factory=dict)
    clock: str = "2026-01-01T00:00:00+00:00"

    def upsert(
        self,
        *,
        profile_id: str,
        purpose,
        provider: str,
        model_id: str,
        base_url: str | None,
        credential_id: str | None,
        parameters,
        status: ProfileStatus,
    ) -> WorkspaceAiProfile:
        existing = self.rows.get(purpose)
        if existing is not None:
            profile_id = existing.profile_id
            created_at = existing.created_at
        else:
            created_at = self.clock
        profile = WorkspaceAiProfile(
            profile_id=profile_id,
            workspace_id=self.workspace_id,
            purpose=purpose,
            provider=provider,
            model_id=model_id,
            base_url=base_url,
            credential_id=credential_id,
            parameters=dict(parameters),
            status=status,
            created_at=created_at,
            updated_at=self.clock,
        )
        self.rows[purpose] = profile
        return profile

    def get(self, purpose) -> WorkspaceAiProfile | None:
        return self.rows.get(purpose)

    def get_by_id(self, profile_id: str) -> WorkspaceAiProfile | None:
        for row in self.rows.values():
            if row.profile_id == profile_id:
                return row
        return None

    def list(self) -> tuple[WorkspaceAiProfile, ...]:
        return tuple(self.rows.values())

    def disable(self, purpose) -> WorkspaceAiProfile:
        existing = self.rows[purpose]
        updated = replace(existing, status=ProfileStatus.DISABLED)
        self.rows[purpose] = updated
        return updated


def _env_view(**overrides: object) -> EnvAiFallbackView:
    base = EnvAiFallbackView(
        llm_provider="openrouter",
        openrouter_model="openrouter/auto",
        openrouter_base_url="https://openrouter.ai/api/v1",
        openrouter_embedding_model="qwen/qwen3-embedding-8b",
        openrouter_rewrite_model="openrouter/rewrite",
        ollama_model="llama3",
        ollama_base_url="http://127.0.0.1:11434",
        openai_model="gpt-4o",
        openai_embedding_model="text-embedding-3-small",
        anthropic_model="claude-3",
        gemini_model="gemini-1.5",
        gemini_embedding_model="models/gemini-embedding-2",
        rag_judge_provider="openrouter",
        rag_judge_model="judge-model",
        rag_judge_base_url="https://openrouter.ai/api/v1",
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


def test_activate_credential_backed_happy_path() -> None:
    credentials = FakeCredentialStore()
    credentials.put(credential_id="cred_1", provider="openrouter")
    profiles = FakeProfileStore()
    activate = ActivateWorkspaceAiProfile(
        profile_store=profiles,
        credential_store=credentials,
        new_id=lambda: "prof_fixed",
    )
    created = activate.execute(
        ActivateWorkspaceAiProfileRequest(
            purpose="chat",
            provider="openrouter",
            model_id="openrouter/auto",
            base_url="https://openrouter.ai/api/v1",
            credential_id="cred_1",
            parameters={"temperature": 0.2},
        )
    )
    assert created.profile_id == "prof_fixed"
    assert created.credential_id == "cred_1"
    assert created.status is ProfileStatus.ACTIVE


def test_activate_rejects_capability_mismatch() -> None:
    credentials = FakeCredentialStore()
    credentials.put(credential_id="cred_1", provider="anthropic")
    activate = ActivateWorkspaceAiProfile(
        profile_store=FakeProfileStore(),
        credential_store=credentials,
    )
    with pytest.raises(ProfileActivationError):
        activate.execute(
            ActivateWorkspaceAiProfileRequest(
                purpose="embedding",
                provider="anthropic",
                model_id="claude-3",
                base_url=None,
                credential_id="cred_1",
            )
        )


def test_activate_rejects_missing_disabled_revoked_wrong_provider() -> None:
    credentials = FakeCredentialStore()
    activate = ActivateWorkspaceAiProfile(
        profile_store=FakeProfileStore(),
        credential_store=credentials,
    )
    with pytest.raises(ProfileCredentialError):
        activate.execute(
            ActivateWorkspaceAiProfileRequest(
                purpose="chat",
                provider="openrouter",
                model_id="m",
                base_url=None,
                credential_id="cred_missing",
            )
        )
    credentials.put(credential_id="cred_1", provider="openrouter", status=CredentialStatus.DISABLED)
    with pytest.raises(ProfileCredentialError):
        activate.execute(
            ActivateWorkspaceAiProfileRequest(
                purpose="chat",
                provider="openrouter",
                model_id="m",
                base_url=None,
                credential_id="cred_1",
            )
        )
    credentials.put(credential_id="cred_2", provider="openai")
    with pytest.raises(ProfileCredentialError):
        activate.execute(
            ActivateWorkspaceAiProfileRequest(
                purpose="chat",
                provider="openrouter",
                model_id="m",
                base_url=None,
                credential_id="cred_2",
            )
        )


def test_activate_ollama_without_credential() -> None:
    activate = ActivateWorkspaceAiProfile(
        profile_store=FakeProfileStore(),
        credential_store=FakeCredentialStore(),
        new_id=lambda: "prof_ollama",
    )
    created = activate.execute(
        ActivateWorkspaceAiProfileRequest(
            purpose="chat",
            provider="ollama",
            model_id="llama3",
            base_url="http://127.0.0.1:11434",
            credential_id=None,
        )
    )
    assert created.credential_id is None
    assert created.provider == "ollama"


def test_activate_ollama_rejects_unrelated_credential() -> None:
    credentials = FakeCredentialStore()
    credentials.put(credential_id="cred_1", provider="openrouter")
    activate = ActivateWorkspaceAiProfile(
        profile_store=FakeProfileStore(),
        credential_store=credentials,
    )
    with pytest.raises(ProfileCredentialError):
        activate.execute(
            ActivateWorkspaceAiProfileRequest(
                purpose="chat",
                provider="ollama",
                model_id="llama3",
                base_url="http://127.0.0.1:11434",
                credential_id="cred_1",
            )
        )


def test_activate_rejects_blank_model() -> None:
    credentials = FakeCredentialStore()
    credentials.put()
    activate = ActivateWorkspaceAiProfile(
        profile_store=FakeProfileStore(),
        credential_store=credentials,
    )
    with pytest.raises(ProfileValidationError):
        activate.execute(
            ActivateWorkspaceAiProfileRequest(
                purpose="chat",
                provider="openrouter",
                model_id=" ",
                base_url=None,
                credential_id="cred_1",
            )
        )


def _resolver(
    *,
    profiles: FakeProfileStore,
    credentials: FakeCredentialStore,
    workspace_id: str = "ws-a",
    env_fallback_enabled: bool = False,
    env_fallback_workspace_id: str | None = None,
    env_fallback: EnvAiFallbackView | None = None,
) -> ResolveWorkspaceAiProfile:
    return ResolveWorkspaceAiProfile(
        profile_store=profiles,
        credential_store=credentials,
        workspace_id=workspace_id,
        env_fallback_enabled=env_fallback_enabled,
        env_fallback_workspace_id=env_fallback_workspace_id,
        env_fallback=env_fallback,
    )


def test_resolve_sql_active_success() -> None:
    credentials = FakeCredentialStore()
    credentials.put(credential_id="cred_1", provider="openrouter")
    profiles = FakeProfileStore()
    ActivateWorkspaceAiProfile(
        profile_store=profiles,
        credential_store=credentials,
        new_id=lambda: "prof_1",
    ).execute(
        ActivateWorkspaceAiProfileRequest(
            purpose="chat",
            provider="openrouter",
            model_id="openrouter/auto",
            base_url="https://openrouter.ai/api/v1",
            credential_id="cred_1",
        )
    )
    resolved = _resolver(profiles=profiles, credentials=credentials).execute("chat")
    assert resolved.source == "sql"
    assert resolved.credential_id == "cred_1"
    assert "api_key" not in repr(resolved)


def test_resolve_disabled_corrupt_revoked_never_falls_through_to_env() -> None:
    credentials = FakeCredentialStore()
    credentials.put(credential_id="cred_1", provider="openrouter")
    profiles = FakeProfileStore()
    ActivateWorkspaceAiProfile(
        profile_store=profiles,
        credential_store=credentials,
        new_id=lambda: "prof_1",
    ).execute(
        ActivateWorkspaceAiProfileRequest(
            purpose="chat",
            provider="openrouter",
            model_id="openrouter/auto",
            base_url="https://openrouter.ai/api/v1",
            credential_id="cred_1",
        )
    )
    env = _env_view()
    resolver = _resolver(
        profiles=profiles,
        credentials=credentials,
        env_fallback_enabled=True,
        env_fallback_workspace_id="ws-a",
        env_fallback=env,
    )
    profiles.disable("chat")
    with pytest.raises(ProfileActivationError):
        resolver.execute("chat")

    profiles.rows["chat"] = replace(
        profiles.rows["chat"],
        status=ProfileStatus.ACTIVE,
        parameters={"api_key": "sk-leak"},  # type: ignore[arg-type]
    )
    with pytest.raises(ProfileActivationError):
        resolver.execute("chat")

    profiles.rows["chat"] = replace(
        profiles.rows["chat"],
        parameters={},
        provider="anthropic",
        purpose="embedding",  # type: ignore[arg-type]
    )
    # purpose key still "chat" in store but provider/purpose mismatch on row
    profiles.rows["chat"] = replace(
        profiles.get("chat"),  # type: ignore[arg-type]
        purpose="chat",
        provider="anthropic",
        model_id="claude",
        base_url=None,
        credential_id="cred_1",
        parameters={},
        status=ProfileStatus.ACTIVE,
    )
    # credential provider mismatch / capability: anthropic chat ok but cred is openrouter
    with pytest.raises(ProfileCredentialError):
        resolver.execute("chat")

    profiles.rows["chat"] = replace(
        profiles.rows["chat"],
        provider="openrouter",
        credential_id="cred_1",
        base_url="https://openrouter.ai/api/v1",
    )
    credentials.revoke_active("openrouter")
    with pytest.raises(ProfileCredentialError):
        resolver.execute("chat")


def test_resolve_missing_sql_requires_dual_gate() -> None:
    profiles = FakeProfileStore()
    credentials = FakeCredentialStore()
    env = _env_view()
    with pytest.raises(ProfileNotFoundError):
        _resolver(profiles=profiles, credentials=credentials).execute("chat")
    with pytest.raises(ProfileNotFoundError):
        _resolver(
            profiles=profiles,
            credentials=credentials,
            env_fallback_enabled=True,
            env_fallback_workspace_id=None,
            env_fallback=env,
        ).execute("chat")
    with pytest.raises(ProfileNotFoundError):
        _resolver(
            profiles=profiles,
            credentials=credentials,
            workspace_id="ws-other",
            env_fallback_enabled=True,
            env_fallback_workspace_id="ws-a",
            env_fallback=env,
        ).execute("chat")
    resolved = _resolver(
        profiles=profiles,
        credentials=credentials,
        env_fallback_enabled=True,
        env_fallback_workspace_id="ws-a",
        env_fallback=env,
    ).execute("chat")
    assert resolved.source == "env"
    assert resolved.credential_id is None
    assert resolved.provider == "openrouter"
    assert resolved.model_id == "openrouter/auto"


def test_resolve_env_purpose_mappings() -> None:
    profiles = FakeProfileStore()
    credentials = FakeCredentialStore()
    ollama_chat = _env_view(llm_provider="ollama")
    resolver = _resolver(
        profiles=profiles,
        credentials=credentials,
        env_fallback_enabled=True,
        env_fallback_workspace_id="ws-a",
        env_fallback=ollama_chat,
    )
    chat = resolver.execute("chat")
    assert chat.provider == "ollama"
    assert chat.model_id == "llama3"
    embedding = resolver.execute("embedding")
    assert embedding.provider == "openrouter"
    assert embedding.model_id == "qwen/qwen3-embedding-8b"
    rewrite = resolver.execute("rewrite")
    assert rewrite.provider == "openrouter"
    assert rewrite.model_id == "openrouter/rewrite"
    judge = resolver.execute("judge")
    assert judge.provider == "openrouter"
    assert judge.model_id == "judge-model"
    assert judge.parameters == {}


def test_resolve_ollama_sql_without_credential() -> None:
    profiles = FakeProfileStore()
    credentials = FakeCredentialStore()
    ActivateWorkspaceAiProfile(
        profile_store=profiles,
        credential_store=credentials,
        new_id=lambda: "prof_o",
    ).execute(
        ActivateWorkspaceAiProfileRequest(
            purpose="chat",
            provider="ollama",
            model_id="llama3",
            base_url="http://127.0.0.1:11434",
            credential_id=None,
        )
    )
    resolved = _resolver(profiles=profiles, credentials=credentials).execute("chat")
    assert resolved.source == "sql"
    assert resolved.credential_id is None
