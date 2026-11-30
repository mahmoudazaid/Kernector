"""System AI configuration application use cases (#520)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from application.providers.system_ai import (
    GetSystemAiConfiguration,
    UpsertSystemAiConfiguration,
    UpsertSystemAiConfigurationRequest,
)
from domain.providers.credentials import CredentialStatus, DeploymentCredential
from domain.providers.errors import ProfileCredentialError
from domain.providers.system_ai import SystemAiConfiguration


@dataclass
class FakeDeploymentCredentialStore:
    rows: dict[str, DeploymentCredential] = field(default_factory=dict)

    def insert_active(self, **kwargs):  # pragma: no cover - unused in these tests
        raise NotImplementedError

    def replace_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def rotate_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def disable_active(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def revoke_active(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def get_active(self, provider: str) -> DeploymentCredential | None:
        for row in self.rows.values():
            if row.provider == provider and row.status == CredentialStatus.ACTIVE:
                return row
        return None

    def get(self, credential_id: str) -> DeploymentCredential | None:
        return self.rows.get(credential_id)

    def list(self) -> tuple[DeploymentCredential, ...]:
        return tuple(self.rows.values())


@dataclass
class FakeConfigStore:
    row: SystemAiConfiguration | None = None

    def get(self) -> SystemAiConfiguration | None:
        return self.row

    def upsert(self, **kwargs) -> SystemAiConfiguration:
        now = "2026-01-01T00:00:00+00:00"
        created = now if self.row is None else self.row.created_at
        self.row = SystemAiConfiguration(
            primary_provider=kwargs["primary_provider"],
            provider_base_url=kwargs["provider_base_url"],
            credential_id=kwargs["credential_id"],
            default_chat_model=kwargs["default_chat_model"],
            allowed_chat_models=tuple(kwargs["allowed_chat_models"]),
            embedding_model=kwargs["embedding_model"],
            provider_timeout=kwargs["provider_timeout"],
            ollama_base_url=kwargs["ollama_base_url"],
            ollama_default_model=kwargs["ollama_default_model"],
            ollama_timeout=kwargs["ollama_timeout"],
            ollama_probe_timeout=kwargs["ollama_probe_timeout"],
            created_at=created,
            updated_at=now,
        )
        return self.row


def _active_openrouter() -> DeploymentCredential:
    return DeploymentCredential(
        credential_id="cred_or",
        provider="openrouter",
        key_hint="cret",
        status=CredentialStatus.ACTIVE,
        encryption_key_version=1,
        created_by="usr_admin",
        created_at="t",
        updated_at="t",
    )


def test_get_resolves_hint_from_credential_store() -> None:
    creds = FakeDeploymentCredentialStore(rows={"cred_or": _active_openrouter()})
    cfg = FakeConfigStore(
        row=SystemAiConfiguration(
            primary_provider="openrouter",
            provider_base_url=None,
            credential_id="cred_or",
            default_chat_model="model-a",
            allowed_chat_models=("model-a",),
            embedding_model="embed-a",
            provider_timeout=120.0,
            ollama_base_url=None,
            ollama_default_model=None,
            ollama_timeout=None,
            ollama_probe_timeout=None,
            created_at="t",
            updated_at="t",
        )
    )
    view = GetSystemAiConfiguration(
        config_store=cfg, credential_store=creds
    ).execute()
    assert view is not None
    assert view.credential_key_hint == "cret"


def test_upsert_requires_active_matching_credential() -> None:
    creds = FakeDeploymentCredentialStore()
    cfg = FakeConfigStore()
    use_case = UpsertSystemAiConfiguration(config_store=cfg, credential_store=creds)
    request = UpsertSystemAiConfigurationRequest(
        primary_provider="openrouter",
        provider_base_url=None,
        credential_id="cred_missing",
        default_chat_model="model-a",
        allowed_chat_models=["model-a"],
        embedding_model="embed-a",
        provider_timeout=120.0,
        ollama_base_url=None,
        ollama_default_model=None,
        ollama_timeout=None,
        ollama_probe_timeout=None,
    )
    with pytest.raises(ProfileCredentialError):
        use_case.execute(request)
    creds.rows["cred_or"] = _active_openrouter()
    ok = UpsertSystemAiConfigurationRequest(
        primary_provider="openrouter",
        provider_base_url=None,
        credential_id="cred_or",
        default_chat_model="model-a",
        allowed_chat_models=["model-a"],
        embedding_model="embed-a",
        provider_timeout=120.0,
        ollama_base_url=None,
        ollama_default_model=None,
        ollama_timeout=None,
        ollama_probe_timeout=None,
    )
    saved = use_case.execute(ok)
    assert saved.credential_id == "cred_or"


def test_upsert_allows_null_credential_for_ollama_but_needs_openrouter_embedding() -> None:
    creds = FakeDeploymentCredentialStore()
    cfg = FakeConfigStore()
    use_case = UpsertSystemAiConfiguration(config_store=cfg, credential_store=creds)
    request = UpsertSystemAiConfigurationRequest(
        primary_provider="ollama",
        provider_base_url="http://127.0.0.1:11434",
        credential_id=None,
        default_chat_model="llama3.2",
        allowed_chat_models=["llama3.2"],
        embedding_model="embed-a",
        provider_timeout=60.0,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_default_model="llama3.2",
        ollama_timeout=60.0,
        ollama_probe_timeout=60.0,
    )
    with pytest.raises(ProfileCredentialError, match="openrouter"):
        use_case.execute(request)
    creds.rows["cred_or"] = _active_openrouter()
    saved = use_case.execute(request)
    assert saved.credential_id is None
    assert saved.primary_provider == "ollama"
