"""Current credential summary projection (#465)."""

from __future__ import annotations

from application.providers.credential_summary import (
    GetCurrentCredentialSummary,
    ListCurrentCredentialSummaries,
    project_current_summaries,
)
from application.providers.credentials import (
    CreateWorkspaceCredential,
    CreateWorkspaceCredentialRequest,
    DisableWorkspaceCredential,
    RevokeWorkspaceCredential,
)
from domain.providers.credentials import CredentialStatus, WorkspaceCredential
from test.application.providers.test_credentials import FakeCredentialStore


def test_active_wins_over_historical_terminal_rows() -> None:
    store = FakeCredentialStore()
    create = CreateWorkspaceCredential(store=store)
    create.execute(
        CreateWorkspaceCredentialRequest(
            provider="openai",
            plaintext_secret="test-openai-primary-001",
            created_by="usr_admin",
        )
    )
    RevokeWorkspaceCredential(store=store).execute("openai")
    store.clock = "2026-02-01T00:00:00+00:00"
    active = create.execute(
        CreateWorkspaceCredentialRequest(
            provider="openai",
            plaintext_secret="test-openai-primary-002",
            created_by="usr_admin",
        )
    )
    summaries = ListCurrentCredentialSummaries(store=store).execute()
    assert len(summaries) == 1
    assert summaries[0].credential_id == active.credential_id
    assert summaries[0].status == CredentialStatus.ACTIVE
    assert len(store.list()) >= 2


def test_disabled_only_provider_returns_disabled_summary() -> None:
    store = FakeCredentialStore()
    CreateWorkspaceCredential(store=store).execute(
        CreateWorkspaceCredentialRequest(
            provider="anthropic",
            plaintext_secret="test-anthropic-key-001",
            created_by="usr_admin",
        )
    )
    disabled = DisableWorkspaceCredential(store=store).execute("anthropic")
    summary = GetCurrentCredentialSummary(store=store).execute("anthropic")
    assert summary == disabled
    assert summary is not None and summary.status == CredentialStatus.DISABLED


def test_most_recent_terminal_when_multiple_history() -> None:
    rows = (
        WorkspaceCredential(
            credential_id="cred_old",
            workspace_id="ws-a",
            provider="gemini",
            key_hint="old1",
            status=CredentialStatus.REVOKED,
            encryption_key_version=1,
            created_by="usr_admin",
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        ),
        WorkspaceCredential(
            credential_id="cred_new",
            workspace_id="ws-a",
            provider="gemini",
            key_hint="new2",
            status=CredentialStatus.DISABLED,
            encryption_key_version=1,
            created_by="usr_admin",
            created_at="2026-01-02T00:00:00+00:00",
            updated_at="2026-03-01T00:00:00+00:00",
        ),
    )
    summaries = project_current_summaries(rows)
    assert len(summaries) == 1
    assert summaries[0].credential_id == "cred_new"
    assert summaries[0].status == CredentialStatus.DISABLED


def test_summary_never_includes_secret_fields() -> None:
    store = FakeCredentialStore()
    CreateWorkspaceCredential(store=store).execute(
        CreateWorkspaceCredentialRequest(
            provider="openrouter",
            plaintext_secret="super-secret-openrouter-key",
            created_by="usr_admin",
        )
    )
    summary = GetCurrentCredentialSummary(store=store).execute("openrouter")
    assert summary is not None
    payload = str(summary)
    assert "super-secret-openrouter-key" not in payload
    assert summary.key_hint != "super-secret-openrouter-key"
