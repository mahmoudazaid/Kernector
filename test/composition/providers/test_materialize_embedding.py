"""Materialize EmbeddingModel from resolved workspace AI profiles (#464)."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import cast

import pytest

from domain.providers.credentials import CredentialStatus, WorkspaceCredential
from domain.providers.errors import CredentialNotFoundError, ProfileCredentialError
from domain.providers.profiles import (
    ProfileStatus,
    ResolvedAiProfile,
    WorkspaceAiProfile,
)
from infrastructure.config import Settings


@dataclass
class _FakeReveal:
    secret: str | None = "vault-embed-secret"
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


@dataclass
class _RecordingClient:
    documents: list[list[float]]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        assert texts == ["hello"]
        return self.documents

    def embed_query(self, text: str) -> list[float]:
        raise NotImplementedError


def _sql_embedding_profile(**overrides: object) -> ResolvedAiProfile:
    values: dict[str, object] = {
        "purpose": "embedding",
        "provider": "openrouter",
        "model_id": "sql/embed-model",
        "base_url": "https://openrouter.ai/api/v1",
        "credential_id": "cred_1",
        "parameters": {},
        "source": "sql",
    }
    values.update(overrides)
    return ResolvedAiProfile(**values)  # type: ignore[arg-type]


def test_sql_embedding_profile_uses_vault_secret_not_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    from composition.providers.embedding import materialize_embedding_model

    reveal = _FakeReveal(secret="vault-embed-secret")
    client = _RecordingClient(documents=[[0.1, 0.2]])

    model = materialize_embedding_model(
        _sql_embedding_profile(model_id="sql/embed-model"),
        reveal=reveal,
        timeout=5.0,
        client=client,
    )

    assert reveal.calls == ["openrouter"]
    assert list(model.embed_documents(["hello"])) == [[0.1, 0.2]]


def test_sql_embedding_profile_maps_missing_vault_secret_to_typed_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key-MUST-NOT-APPEAR")
    from composition.providers.embedding import materialize_embedding_model

    with pytest.raises(ProfileCredentialError, match="credential") as raised:
        materialize_embedding_model(
            _sql_embedding_profile(),
            reveal=_FakeReveal(
                error=CredentialNotFoundError("active credential not found")
            ),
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

    def put(self, *, credential_id: str = "cred_1", provider: str = "openrouter") -> WorkspaceCredential:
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

    def put_embedding(self, *, model_id: str = "sql/embed-model") -> WorkspaceAiProfile:
        profile = WorkspaceAiProfile(
            profile_id="prof_embed",
            workspace_id=self.workspace_id,
            purpose="embedding",
            provider="openrouter",
            model_id=model_id,
            base_url="https://openrouter.ai/api/v1",
            credential_id="cred_1",
            parameters={},
            status=ProfileStatus.ACTIVE,
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        self.rows["embedding"] = profile
        return profile


def test_workspace_embedding_resolves_sql_profile_then_materializes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    from composition.providers.embedding import build_workspace_embedding_model

    credentials = _FakeCredentialStore()
    credentials.put()
    profiles = _FakeProfileStore()
    profiles.put_embedding(model_id="workspace/embed-v1")
    client = _RecordingClient(documents=[[0.3, 0.4]])

    model = build_workspace_embedding_model(
        SimpleNamespace(
            workspace_ai_env_fallback=False,
            workspace_ai_env_fallback_workspace_id=None,
            openrouter=SimpleNamespace(timeout=5.0),
        ),
        workspace_id="ws-a",
        profile_store=profiles,
        credential_store=credentials,
        reveal=_FakeReveal(secret="vault-embed-secret"),
        client=client,
    )

    assert list(model.embed_documents(["hello"])) == [[0.3, 0.4]]


def test_processing_profile_fingerprint_tracks_resolved_embedding_model(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#380: embedding profile change must change processing fingerprint."""
    monkeypatch.setenv("OPENROUTER_EMBEDDING_MODEL", "env/embed-should-not-win")
    from composition.container import build_processing_profile
    from infrastructure.providers.secret_crypto import SecretCrypto
    from infrastructure.providers.sql_profiles import SqlProfileStore
    from infrastructure.providers.sql_store import SqlCredentialStore

    catalog = tmp_path / "catalog.sqlite"
    crypto = SecretCrypto(master_key=b"\x66" * 32, key_version=1)
    store = SqlCredentialStore(catalog, "ws-a", crypto=crypto)
    store.insert_active(
        credential_id="cred_1",
        provider="openrouter",
        plaintext_secret="vault-embed-secret",
        key_hint="hint",
        created_by="usr_admin",
    )
    profiles = SqlProfileStore(catalog, "ws-a")
    profiles.upsert(
        profile_id="prof_1",
        purpose="embedding",
        provider="openrouter",
        model_id="workspace/embed-v1",
        base_url="https://openrouter.ai/api/v1",
        credential_id="cred_1",
        parameters={},
        status=ProfileStatus.ACTIVE,
    )
    settings = cast(
        Settings,
        SimpleNamespace(
            workspace_ai_env_fallback=False,
            workspace_ai_env_fallback_workspace_id=None,
            openrouter=SimpleNamespace(
                timeout=5.0, embedding_model="env/embed-should-not-win"
            ),
            chunking=SimpleNamespace(chunk_size=800, chunk_overlap=100),
            document_catalog=SimpleNamespace(sql_path=catalog, workspace_id="ws-a"),
            credential_vault=SimpleNamespace(
                master_key=b"\x66" * 32, key_version=1
            ),
        ),
    )

    first = build_processing_profile(settings, workspace_id="ws-a")
    assert first.embedding_model == "workspace/embed-v1"
    first_fp = first.fingerprint

    profiles.upsert(
        profile_id="prof_1",
        purpose="embedding",
        provider="openrouter",
        model_id="workspace/embed-v2",
        base_url="https://openrouter.ai/api/v1",
        credential_id="cred_1",
        parameters={},
        status=ProfileStatus.ACTIVE,
    )
    second = build_processing_profile(settings, workspace_id="ws-a")
    assert second.embedding_model == "workspace/embed-v2"
    assert second.fingerprint != first_fp
