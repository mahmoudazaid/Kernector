"""TestWorkspaceCredential probe use case (#465)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from application.providers.credential_test import TestWorkspaceCredential
from application.providers.credentials import (
    CreateWorkspaceCredential,
    CreateWorkspaceCredentialRequest,
    DisableWorkspaceCredential,
    RevokeWorkspaceCredential,
)
from domain.providers.credentials import CredentialStatus
from domain.providers.errors import CredentialInactiveError, CredentialNotFoundError
from domain.providers.probe import ProbeOutcome
from test.application.providers.test_credentials import FakeCredentialStore


@dataclass
class FakeReveal:
    store: FakeCredentialStore
    revealed: list[str] = field(default_factory=list)

    def reveal_active_secret(self, provider: str) -> str:
        active = self.store.get_active(provider)
        if active is None:
            raise CredentialNotFoundError("active credential not found")
        secret = self.store.secrets[active.credential_id]
        self.revealed.append(secret)
        return secret


@dataclass
class RecordingProbe:
    outcome: ProbeOutcome
    calls: list[tuple[str, str]] = field(default_factory=list)

    def probe(self, provider: str, plaintext_secret: str) -> ProbeOutcome:
        self.calls.append((provider, plaintext_secret))
        return self.outcome


def test_configured_outcome_does_not_return_secret() -> None:
    store = FakeCredentialStore()
    CreateWorkspaceCredential(store=store).execute(
        CreateWorkspaceCredentialRequest(
            provider="openai",
            plaintext_secret="test-openai-primary-001",
            created_by="usr_admin",
        )
    )
    probe = RecordingProbe(ProbeOutcome.CONFIGURED)
    result = TestWorkspaceCredential(
        store=store, reveal=FakeReveal(store), probe=probe
    ).execute("openai")
    assert result is ProbeOutcome.CONFIGURED
    assert result.to_json() == "configured"
    assert probe.calls == [("openai", "test-openai-primary-001")]


def test_invalid_key_json_uses_hyphen() -> None:
    store = FakeCredentialStore()
    CreateWorkspaceCredential(store=store).execute(
        CreateWorkspaceCredentialRequest(
            provider="openai",
            plaintext_secret="test-openai-primary-001",
            created_by="usr_admin",
        )
    )
    result = TestWorkspaceCredential(
        store=store,
        reveal=FakeReveal(store),
        probe=RecordingProbe(ProbeOutcome.INVALID_KEY),
    ).execute("openai")
    assert result.to_json() == "invalid-key"


def test_disabled_credential_raises_without_probing() -> None:
    store = FakeCredentialStore()
    CreateWorkspaceCredential(store=store).execute(
        CreateWorkspaceCredentialRequest(
            provider="anthropic",
            plaintext_secret="test-anthropic-key-001",
            created_by="usr_admin",
        )
    )
    DisableWorkspaceCredential(store=store).execute("anthropic")
    probe = RecordingProbe(ProbeOutcome.CONFIGURED)
    with pytest.raises(CredentialInactiveError):
        TestWorkspaceCredential(
            store=store, reveal=FakeReveal(store), probe=probe
        ).execute("anthropic")
    assert probe.calls == []


def test_revoked_credential_raises_without_probing() -> None:
    store = FakeCredentialStore()
    CreateWorkspaceCredential(store=store).execute(
        CreateWorkspaceCredentialRequest(
            provider="gemini",
            plaintext_secret="test-gemini-key-0001",
            created_by="usr_admin",
        )
    )
    RevokeWorkspaceCredential(store=store).execute("gemini")
    probe = RecordingProbe(ProbeOutcome.CONFIGURED)
    with pytest.raises(CredentialInactiveError) as excinfo:
        TestWorkspaceCredential(
            store=store, reveal=FakeReveal(store), probe=probe
        ).execute("gemini")
    assert "revoked" in str(excinfo.value)
    assert probe.calls == []
    assert CredentialStatus.REVOKED.value in str(excinfo.value)


def test_missing_credential_is_not_found() -> None:
    store = FakeCredentialStore()
    probe = RecordingProbe(ProbeOutcome.CONFIGURED)
    with pytest.raises(CredentialNotFoundError):
        TestWorkspaceCredential(
            store=store, reveal=FakeReveal(store), probe=probe
        ).execute("openai")
    assert probe.calls == []


def test_unavailable_probe_outcome() -> None:
    store = FakeCredentialStore()
    CreateWorkspaceCredential(store=store).execute(
        CreateWorkspaceCredentialRequest(
            provider="openrouter",
            plaintext_secret="test-openrouter-key-001",
            created_by="usr_admin",
        )
    )
    result = TestWorkspaceCredential(
        store=store,
        reveal=FakeReveal(store),
        probe=RecordingProbe(ProbeOutcome.UNAVAILABLE),
    ).execute("openrouter")
    assert result is ProbeOutcome.UNAVAILABLE
    assert result.to_json() == "unavailable"
