"""Migrate env AI into deployment Provider registry (#466) — port fakes."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from application.providers.embedding_identity import (
    equivalent_embedding_model_identities,
    processing_embedding_model_field,
)
from application.providers.migrate_env_ai import (
    EnvAiMigrationInput,
    MigrateEnvAiToDeployment,
)
from application.providers.profiles import EnvAiFallbackView
from application.providers.resolve_deployment_ai import ResolveDeploymentAiPurpose
from domain.providers.credentials import CredentialStatus, DeploymentCredential
from domain.providers.defaults_eligibility import is_eligible_for_default
from domain.providers.errors import ProfileCredentialError, ProfileValidationError
from domain.providers.system_ai_providers import (
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
    display_name_for,
    humanize_model_id,
    via_label_for,
)


def _card(
    provider: str,
    *,
    status: str = "active",
    base_url: str | None = None,
) -> ProviderCardView:
    return ProviderCardView(
        provider=provider,
        display_name=display_name_for(provider),
        status=status,  # type: ignore[arg-type]
        base_url=base_url
        or (
            "https://openrouter.ai/api/v1"
            if provider == "openrouter"
            else "http://localhost:11434"
        ),
        request_timeout=60.0,
        probe_timeout=5.0 if provider == "ollama" else None,
        credential_key_hint="cret" if provider == "openrouter" else None,
        credential_status="active" if provider == "openrouter" else None,
        available_model_count=0,
        allowed_model_count=0,
        supports_embeddings=provider == "openrouter",
    )


def _model(
    provider: str,
    model_id: str,
    *,
    supports_chat: bool = False,
    supports_embedding: bool = False,
    capability_status: str = "unverified",
    enabled: bool = True,
    capability_source: str | None = None,
    verified_at: str | None = None,
) -> ProviderModelView:
    return ProviderModelView(
        provider=provider,
        model_id=model_id,
        display_name=humanize_model_id(model_id),
        via_label=via_label_for(provider),
        supports_chat=supports_chat,
        supports_embedding=supports_embedding,
        capability_status=capability_status,  # type: ignore[arg-type]
        enabled=enabled,
        updated_at="2020-01-01T00:00:00+00:00",
        capability_source=capability_source,
        verified_at=verified_at,
    )


@dataclass
class FakeDeploymentCredentialStore:
    rows: dict[str, DeploymentCredential] = field(default_factory=dict)
    insert_calls: list[dict[str, object]] = field(default_factory=list)
    replace_calls: int = 0
    rotate_calls: int = 0

    def insert_active(
        self,
        *,
        credential_id: str,
        provider: str,
        plaintext_secret: str,
        key_hint: str,
        created_by: str,
    ) -> DeploymentCredential:
        self.insert_calls.append(
            {
                "credential_id": credential_id,
                "provider": provider,
                "plaintext_secret": plaintext_secret,
                "key_hint": key_hint,
                "created_by": created_by,
            }
        )
        row = DeploymentCredential(
            credential_id=credential_id,
            provider=provider,
            key_hint=key_hint,
            status=CredentialStatus.ACTIVE,
            encryption_key_version=1,
            created_by=created_by,
            created_at="2020-01-01T00:00:00+00:00",
            updated_at="2020-01-01T00:00:00+00:00",
        )
        self.rows[credential_id] = row
        return row

    def replace_active_secret(self, *args, **kwargs):  # pragma: no cover
        self.replace_calls += 1
        raise AssertionError("replace_active_secret must not be called")

    def rotate_active_secret(self, *args, **kwargs):  # pragma: no cover
        self.rotate_calls += 1
        raise AssertionError("rotate_active_secret must not be called")

    def disable_active(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def revoke_active(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def get_active(self, provider: str) -> DeploymentCredential | None:
        for row in self.rows.values():
            if row.provider == provider and row.status is CredentialStatus.ACTIVE:
                return row
        return None

    def get(self, credential_id: str) -> DeploymentCredential | None:
        return self.rows.get(credential_id)

    def list(self) -> tuple[DeploymentCredential, ...]:
        return tuple(self.rows.values())


class FakeSystemAiProvidersRepository:
    def __init__(
        self, *, credentials: FakeDeploymentCredentialStore | None = None
    ) -> None:
        self.cards: dict[str, ProviderCardView] = {}
        self.models: dict[tuple[str, str], ProviderModelView] = {}
        self.defaults = SystemAiDefaults(
            chat_provider=None,
            chat_model=None,
            embedding_provider=None,
            embedding_model=None,
        )
        self._credentials = credentials
        self.upsert_openrouter_calls: list[dict[str, object]] = []
        self.upsert_ollama_calls: list[dict[str, object]] = []
        self.ensure_model_calls: list[dict[str, object]] = []
        self.save_defaults_calls: list[dict[str, object]] = []

    def list_provider_cards(self) -> tuple[ProviderCardView, ...]:
        return tuple(self.cards[p] for p in sorted(self.cards))

    def get_provider_card(self, provider: str) -> ProviderCardView | None:
        return self.cards.get(provider)

    def upsert_openrouter(
        self,
        *,
        base_url: str | None,
        request_timeout: float,
        api_key: str | None,
        actor_user_id: str,
        display_name: str | None = None,
    ) -> ProviderCardView:
        self.upsert_openrouter_calls.append(
            {
                "base_url": base_url,
                "request_timeout": request_timeout,
                "api_key": api_key,
                "actor_user_id": actor_user_id,
                "display_name": display_name,
            }
        )
        if api_key is not None and str(api_key).strip():
            raise AssertionError("migration must never pass api_key to upsert_openrouter")
        if self._credentials is None or self._credentials.get_active("openrouter") is None:
            raise ProfileCredentialError(
                "openrouter_api_key is required to configure OpenRouter"
            )
        if "openrouter" in self.cards:
            raise AssertionError("migration must not upsert an existing OpenRouter card")
        card = _card("openrouter", base_url=base_url)
        self.cards["openrouter"] = card
        return card

    def upsert_ollama(
        self,
        *,
        base_url: str | None,
        request_timeout: float,
        probe_timeout: float | None,
        display_name: str | None = None,
    ) -> ProviderCardView:
        self.upsert_ollama_calls.append(
            {
                "base_url": base_url,
                "request_timeout": request_timeout,
                "probe_timeout": probe_timeout,
                "display_name": display_name,
            }
        )
        if "ollama" in self.cards:
            raise AssertionError("migration must not upsert an existing Ollama card")
        card = _card("ollama", base_url=base_url)
        self.cards["ollama"] = card
        return card

    def ensure_model_row(
        self,
        provider: str,
        model_id: str,
        *,
        enabled: bool = True,
        supports_chat: bool = False,
        supports_embedding: bool = False,
        capability_status: str = "unverified",
        availability: str = "available",
        capability_source: str | None = None,
        verified_at: str | None = None,
    ) -> ProviderModelView:
        self.ensure_model_calls.append(
            {
                "provider": provider,
                "model_id": model_id,
                "enabled": enabled,
                "supports_chat": supports_chat,
                "supports_embedding": supports_embedding,
                "capability_status": capability_status,
                "availability": availability,
                "capability_source": capability_source,
                "verified_at": verified_at,
            }
        )
        key = (provider, model_id)
        existing = self.models.get(key)
        if existing is not None:
            return existing
        view = ProviderModelView(
            provider=provider,
            model_id=model_id,
            display_name=humanize_model_id(model_id),
            via_label=via_label_for(provider),
            supports_chat=supports_chat,
            supports_embedding=supports_embedding,
            capability_status=capability_status,  # type: ignore[arg-type]
            enabled=enabled,
            updated_at="2020-01-01T00:00:00+00:00",
            availability=availability,  # type: ignore[arg-type]
            capability_source=capability_source,
            verified_at=verified_at,
        )
        self.models[key] = view
        return view

    def list_models(self, provider: str) -> tuple[ProviderModelView, ...]:
        return tuple(
            m for (p, _), m in sorted(self.models.items()) if p == provider
        )

    def list_eligible_default_models(
        self, provider_id: str, *, purpose: str
    ) -> tuple[ProviderModelView, ...]:
        card = self.cards.get(provider_id)
        if card is None:
            return ()
        connection_status = (
            card.status
            if card.status in {"active", "disabled", "revoked"}
            else "active"
        )
        return tuple(
            model
            for model in self.list_models(provider_id)
            if is_eligible_for_default(
                connection_status=connection_status,
                model_enabled=model.enabled,
                model_availability=model.availability,
                capability_status=model.capability_status,
                supports_chat=model.supports_chat,
                supports_embedding=model.supports_embedding,
                purpose=purpose,  # type: ignore[arg-type]
            )
        )

    def get_defaults(self) -> SystemAiDefaults:
        return self.defaults

    def save_defaults(
        self,
        *,
        chat_provider: str | None,
        chat_model: str | None,
        embedding_provider: str | None,
        embedding_model: str | None,
    ) -> SystemAiDefaults:
        self.save_defaults_calls.append(
            {
                "chat_provider": chat_provider,
                "chat_model": chat_model,
                "embedding_provider": embedding_provider,
                "embedding_model": embedding_model,
            }
        )
        for purpose, provider, model in (
            ("chat", chat_provider, chat_model),
            ("embedding", embedding_provider, embedding_model),
        ):
            if provider is None and model is None:
                continue
            if provider is None or model is None:
                raise ProfileValidationError(
                    f"{purpose} provider and model are required together"
                )
            card = self.cards.get(provider)
            if card is None or card.status != "active":
                raise ProfileValidationError(f"{purpose} provider is not active")
            row = self.models.get((provider, model))
            if row is None:
                raise ProfileValidationError(
                    f"{purpose} model is not in the provider allowlist"
                )
            if not is_eligible_for_default(
                connection_status=card.status,
                model_enabled=row.enabled,
                model_availability=row.availability,
                capability_status=row.capability_status,
                supports_chat=row.supports_chat,
                supports_embedding=row.supports_embedding,
                purpose=purpose,  # type: ignore[arg-type]
            ):
                raise ProfileValidationError(f"{purpose} model is not eligible")
        self.defaults = SystemAiDefaults(
            chat_provider=chat_provider,  # type: ignore[arg-type]
            chat_model=chat_model,
            embedding_provider=embedding_provider,  # type: ignore[arg-type]
            embedding_model=embedding_model,
            configuration_requires_attention=False,
        )
        return self.defaults

    def enable_provider(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def disable_provider(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def revoke_provider(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def rotate_provider_key(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def set_model_enabled(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def remove_model(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def reveal_active_secret(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def get_connection_fingerprint(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def apply_catalog_refresh(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def mark_catalog_refresh_health(self, *args, **kwargs):  # pragma: no cover
        raise NotImplementedError


def _input(**overrides: object) -> EnvAiMigrationInput:
    base = dict(
        llm_provider="openrouter",
        openrouter_api_key="sk-openrouter-secret",
        openrouter_base_url="https://openrouter.ai/api/v1",
        openrouter_timeout=60.0,
        openrouter_models=("openai/gpt-4o-mini", "extra/model"),
        openrouter_model="openai/gpt-4o-mini",
        openrouter_embedding_model="openai/text-embedding-3-small",
        ollama_base_url="http://localhost:11434",
        ollama_timeout=30.0,
        ollama_probe_timeout=5.0,
        ollama_model="llama3.2",
        vault_configured=True,
    )
    base.update(overrides)
    return EnvAiMigrationInput(**base)  # type: ignore[arg-type]


def _migrate(
    request: EnvAiMigrationInput | None = None,
    *,
    repo: FakeSystemAiProvidersRepository | None = None,
    creds: FakeDeploymentCredentialStore | None = None,
) -> tuple[
    object,
    FakeSystemAiProvidersRepository,
    FakeDeploymentCredentialStore,
]:
    credentials = creds or FakeDeploymentCredentialStore()
    providers = repo or FakeSystemAiProvidersRepository(credentials=credentials)
    if providers._credentials is None:
        providers._credentials = credentials
    use_case = MigrateEnvAiToDeployment(
        providers=providers,
        credentials=credentials,
        new_id=lambda: "cred_fixed",
    )
    result = use_case.execute(request or _input())
    return result, providers, credentials


def test_application_module_has_no_infrastructure_import() -> None:
    path = (
        Path(__file__).resolve().parents[3]
        / "application"
        / "providers"
        / "migrate_env_ai.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("infrastructure")
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            assert not node.module.startswith("infrastructure")


def test_ensure_model_row_inserts_verified_default_and_unverified_models_only() -> None:
    result, repo, _creds = _migrate()
    assert result.skipped is False
    assert result.models_ensured >= 3

    chat = repo.models[("openrouter", "openai/gpt-4o-mini")]
    assert chat.supports_chat is True
    assert chat.supports_embedding is False
    assert chat.capability_status == "verified"
    assert chat.capability_source == "migration:env"
    assert chat.verified_at is not None
    assert chat.enabled is True

    embed = repo.models[("openrouter", "openai/text-embedding-3-small")]
    assert embed.supports_embedding is True
    assert embed.supports_chat is False
    assert embed.capability_status == "verified"
    assert embed.capability_source == "migration:env"

    extra = repo.models[("openrouter", "extra/model")]
    assert extra.supports_chat is False
    assert extra.supports_embedding is False
    assert extra.capability_status == "unverified"
    assert extra.enabled is True


def test_ensure_model_row_does_not_overwrite_existing_evidence() -> None:
    creds = FakeDeploymentCredentialStore()
    repo = FakeSystemAiProvidersRepository(credentials=creds)
    repo.cards["openrouter"] = _card("openrouter")
    creds.insert_active(
        credential_id="cred_existing",
        provider="openrouter",
        plaintext_secret="sk-existing",
        key_hint="ting",
        created_by="usr",
    )
    prior = _model(
        "openrouter",
        "openai/gpt-4o-mini",
        supports_chat=True,
        capability_status="verified",
        capability_source="openrouter:catalog",
        verified_at="2019-01-01T00:00:00+00:00",
    )
    repo.models[("openrouter", "openai/gpt-4o-mini")] = prior

    _migrate(
        _input(openrouter_models=("openai/gpt-4o-mini",)),
        repo=repo,
        creds=creds,
    )
    assert repo.models[("openrouter", "openai/gpt-4o-mini")] is prior
    assert prior.capability_source == "openrouter:catalog"


def test_same_model_as_chat_and_models_list_gets_verified_chat_once() -> None:
    _result, repo, _creds = _migrate(
        _input(
            openrouter_models=("openai/gpt-4o-mini",),
            openrouter_model="openai/gpt-4o-mini",
            openrouter_embedding_model="other/embed",
        )
    )
    calls = [
        c
        for c in repo.ensure_model_calls
        if c["provider"] == "openrouter" and c["model_id"] == "openai/gpt-4o-mini"
    ]
    assert len(calls) == 1
    assert calls[0]["capability_status"] == "verified"
    assert calls[0]["supports_chat"] is True


def test_openrouter_owned_models_never_written_under_ollama() -> None:
    _result, repo, _creds = _migrate(
        _input(
            llm_provider="ollama",
            openrouter_models=("openai/gpt-4o-mini",),
            openrouter_model=None,
            ollama_model="llama3.2",
        )
    )
    assert all(c["provider"] == "openrouter" for c in repo.ensure_model_calls if c["model_id"] == "openai/gpt-4o-mini")
    assert ("ollama", "openai/gpt-4o-mini") not in repo.models
    assert ("ollama", "llama3.2") in repo.models


def test_gap_fill_inserts_credential_before_openrouter_connection() -> None:
    result, repo, creds = _migrate()
    assert result.openrouter_credential_inserted is True
    assert result.openrouter_connection_created is True
    assert len(creds.insert_calls) == 1
    assert creds.insert_calls[0]["provider"] == "openrouter"
    assert creds.insert_calls[0]["created_by"] == "system:migrate-env-ai"
    assert creds.insert_calls[0]["plaintext_secret"] == "sk-openrouter-secret"
    assert len(repo.upsert_openrouter_calls) == 1
    assert repo.upsert_openrouter_calls[0]["api_key"] is None
    assert repo.upsert_openrouter_calls[0]["actor_user_id"] == "system:migrate-env-ai"
    assert creds.replace_calls == 0
    assert creds.rotate_calls == 0


def test_existing_active_credential_is_not_replaced() -> None:
    creds = FakeDeploymentCredentialStore()
    creds.insert_active(
        credential_id="cred_prior",
        provider="openrouter",
        plaintext_secret="sk-prior-secret",
        key_hint="cret",
        created_by="usr",
    )
    creds.insert_calls.clear()
    result, repo, creds = _migrate(creds=creds)
    assert result.openrouter_credential_inserted is False
    assert creds.insert_calls == []
    assert result.openrouter_connection_created is True
    assert len(repo.upsert_openrouter_calls) == 1


def test_disabled_openrouter_is_left_untouched() -> None:
    creds = FakeDeploymentCredentialStore()
    repo = FakeSystemAiProvidersRepository(credentials=creds)
    repo.cards["openrouter"] = _card("openrouter", status="disabled")
    result, repo, creds = _migrate(repo=repo, creds=creds)
    assert result.openrouter_credential_inserted is False
    assert result.openrouter_connection_created is False
    assert creds.insert_calls == []
    assert repo.upsert_openrouter_calls == []
    assert not any(c["provider"] == "openrouter" for c in repo.ensure_model_calls)


def test_revoked_openrouter_is_left_untouched() -> None:
    creds = FakeDeploymentCredentialStore()
    repo = FakeSystemAiProvidersRepository(credentials=creds)
    repo.cards["openrouter"] = _card("openrouter", status="revoked")
    result, repo, creds = _migrate(repo=repo, creds=creds)
    assert repo.upsert_openrouter_calls == []
    assert creds.insert_calls == []


def test_existing_ollama_card_is_not_upserted() -> None:
    creds = FakeDeploymentCredentialStore()
    repo = FakeSystemAiProvidersRepository(credentials=creds)
    repo.cards["ollama"] = _card("ollama", status="disabled")
    result, repo, _ = _migrate(repo=repo, creds=creds)
    assert result.ollama_connection_created is False
    assert repo.upsert_ollama_calls == []


def test_missing_vault_with_openrouter_env_key_skips_nonfatal() -> None:
    """Compose keeps vault optional: skip exit-0 instead of hard-failing oneshot."""
    result, repo, creds = _migrate(_input(vault_configured=False))
    assert result.skipped is True
    assert result.skip_reason is not None
    assert "vault master key" in result.skip_reason
    assert repo.cards == {}
    assert creds.insert_calls == []
    assert repo.ensure_model_calls == []


def test_ollama_skips_when_openrouter_key_present_without_vault() -> None:
    """Do not write chat-only SQL when env embedding still works via OR key."""
    result, repo, creds = _migrate(
        _input(
            vault_configured=False,
            llm_provider="ollama",
            openrouter_api_key="sk-openrouter-secret",
            openrouter_model=None,
            openrouter_models=(),
            openrouter_embedding_model="openai/text-embedding-3-small",
            ollama_base_url="http://localhost:11434",
            ollama_model="llama3.2",
        )
    )
    assert result.skipped is True
    assert result.skip_reason is not None
    assert "vault master key" in result.skip_reason
    assert repo.cards == {}
    assert creds.insert_calls == []
    assert repo.ensure_model_calls == []


def test_openrouter_migrates_settings_default_embedding_with_vault() -> None:
    """Effective Settings embedding (incl. hard-coded default) must land in SQL."""
    result, repo, _ = _migrate(
        _input(openrouter_embedding_model="qwen/qwen3-embedding-8b")
    )
    assert result.skipped is False
    assert result.defaults_written is True
    assert ("openrouter", "qwen/qwen3-embedding-8b") in repo.models
    assert repo.defaults.embedding_provider == "openrouter"
    assert repo.defaults.embedding_model == "qwen/qwen3-embedding-8b"


def test_invalid_ollama_base_url_skips_nonfatal() -> None:
    """Non-loopback plain HTTP cannot be stored; soft-skip instead of crashing."""
    result, repo, creds = _migrate(
        _input(
            llm_provider="ollama",
            openrouter_api_key=None,
            openrouter_model=None,
            openrouter_models=(),
            openrouter_embedding_model=None,
            ollama_base_url="http://ollama:11434",
            ollama_model="llama3.2",
        )
    )
    assert result.skipped is True
    assert result.skip_reason is not None
    assert "not fully representable" in result.skip_reason
    assert repo.cards == {}
    assert creds.insert_calls == []
    assert repo.upsert_ollama_calls == []


def test_env_coverage_skips_unrepresentable_openai_chat() -> None:
    result, repo, creds = _migrate(
        _input(
            llm_provider="openai",
            openai_model="gpt-4o-mini",
            openrouter_api_key="sk-openrouter-secret",
        )
    )
    assert result.skipped is True
    assert result.skip_reason is not None
    assert "not fully representable" in result.skip_reason
    assert repo.cards == {}
    assert creds.insert_calls == []
    assert repo.ensure_model_calls == []


def test_ollama_only_migrates_despite_openrouter_embedding_without_key() -> None:
    """Phantom/explicit embedding must not block Ollama chat gap-fill."""
    result, repo, creds = _migrate(
        _input(
            llm_provider="ollama",
            openrouter_api_key=None,
            openrouter_model=None,
            openrouter_models=(),
            openrouter_embedding_model="qwen/qwen3-embedding-8b",
            ollama_base_url="http://localhost:11434",
            ollama_model="llama3.2",
        )
    )
    assert result.skipped is False
    assert result.ollama_connection_created is True
    assert "ollama" in repo.cards
    assert ("ollama", "llama3.2") in repo.models
    assert result.openrouter_connection_created is False
    assert creds.insert_calls == []
    assert repo.defaults.chat_provider == "ollama"
    assert repo.defaults.chat_model == "llama3.2"
    assert repo.defaults.embedding_provider is None
    assert repo.defaults.embedding_model is None


def test_openrouter_only_does_not_invent_ollama_connection() -> None:
    result, repo, _ = _migrate(
        _input(
            ollama_base_url=None,
            ollama_model=None,
        )
    )
    assert result.skipped is False
    assert result.ollama_connection_created is False
    assert repo.upsert_ollama_calls == []
    assert "ollama" not in repo.cards
    assert result.openrouter_connection_created is True


def test_ollama_created_when_provider_ollama_and_model_without_base_url() -> None:
    result, repo, _ = _migrate(
        _input(
            llm_provider="ollama",
            openrouter_api_key=None,
            openrouter_model=None,
            openrouter_models=(),
            openrouter_embedding_model=None,
            ollama_base_url=None,
            ollama_model="llama3.2",
        )
    )
    assert result.skipped is False
    assert result.ollama_connection_created is True
    assert len(repo.upsert_ollama_calls) == 1
    assert repo.upsert_ollama_calls[0]["base_url"] is None


def test_defaults_written_for_openrouter_chat_and_embedding() -> None:
    result, repo, _ = _migrate()
    assert result.defaults_written is True
    assert repo.defaults.chat_provider == "openrouter"
    assert repo.defaults.chat_model == "openai/gpt-4o-mini"
    assert repo.defaults.embedding_provider == "openrouter"
    assert repo.defaults.embedding_model == "openai/text-embedding-3-small"


def test_defaults_pass_through_existing_pair() -> None:
    creds = FakeDeploymentCredentialStore()
    repo = FakeSystemAiProvidersRepository(credentials=creds)
    repo.cards["openrouter"] = _card("openrouter")
    creds.insert_active(
        credential_id="cred_or",
        provider="openrouter",
        plaintext_secret="sk-x",
        key_hint="sk-x",
        created_by="usr",
    )
    repo.models[("openrouter", "prior/chat")] = _model(
        "openrouter",
        "prior/chat",
        supports_chat=True,
        capability_status="verified",
        capability_source="migration:env",
        verified_at="2020-01-01T00:00:00+00:00",
    )
    repo.models[("openrouter", "openai/text-embedding-3-small")] = _model(
        "openrouter",
        "openai/text-embedding-3-small",
        supports_embedding=True,
        capability_status="verified",
        capability_source="migration:env",
        verified_at="2020-01-01T00:00:00+00:00",
    )
    repo.defaults = SystemAiDefaults(
        chat_provider="openrouter",
        chat_model="prior/chat",
        embedding_provider=None,
        embedding_model=None,
    )
    result, repo, _ = _migrate(repo=repo, creds=creds)
    assert result.defaults_written is True
    assert repo.defaults.chat_provider == "openrouter"
    assert repo.defaults.chat_model == "prior/chat"
    assert repo.defaults.embedding_model == "openai/text-embedding-3-small"


def test_attention_flag_skips_defaults() -> None:
    creds = FakeDeploymentCredentialStore()
    repo = FakeSystemAiProvidersRepository(credentials=creds)
    repo.cards["openrouter"] = _card("openrouter")
    creds.insert_active(
        credential_id="cred_or",
        provider="openrouter",
        plaintext_secret="sk-x",
        key_hint="hint",
        created_by="usr",
    )
    repo.defaults = SystemAiDefaults(
        chat_provider=None,
        chat_model=None,
        embedding_provider=None,
        embedding_model=None,
        configuration_requires_attention=True,
    )
    result, repo, _ = _migrate(repo=repo, creds=creds)
    assert result.defaults_written is False
    assert repo.save_defaults_calls == []
    assert repo.defaults.configuration_requires_attention is True


def test_idempotent_second_run_is_no_op_writes() -> None:
    first, repo, creds = _migrate()
    assert first.skipped is False
    ensure_count = len(repo.ensure_model_calls)
    upsert_or = len(repo.upsert_openrouter_calls)
    upsert_ol = len(repo.upsert_ollama_calls)
    inserts = len(creds.insert_calls)
    second, repo, creds = _migrate(repo=repo, creds=creds)
    assert second.skipped is False
    assert second.openrouter_connection_created is False
    assert second.ollama_connection_created is False
    assert second.openrouter_credential_inserted is False
    assert len(creds.insert_calls) == inserts
    assert len(repo.upsert_openrouter_calls) == upsert_or
    assert len(repo.upsert_ollama_calls) == upsert_ol
    # ensure_model_row may be called again but must not mutate
    assert len(repo.ensure_model_calls) >= ensure_count


def test_after_migrate_chat_and_embedding_resolve_from_sql() -> None:
    result, repo, creds = _migrate()
    assert result.skipped is False
    resolve = ResolveDeploymentAiPurpose(
        providers=repo,
        credential_store=creds,
        env_fallback_enabled=True,
        env_fallback=EnvAiFallbackView(
            llm_provider="openrouter",
            openrouter_model="openai/gpt-4o-mini",
            openrouter_base_url="https://openrouter.ai/api/v1",
            openrouter_embedding_model="openai/text-embedding-3-small",
        ),
    )
    chat = resolve.execute("chat")
    embedding = resolve.execute("embedding")
    assert chat.source == "sql"
    assert chat.provider == "openrouter"
    assert chat.model_id == "openai/gpt-4o-mini"
    assert chat.credential_id == "cred_fixed"
    assert embedding.source == "sql"
    assert embedding.provider == "openrouter"
    assert embedding.model_id == "openai/text-embedding-3-small"
    assert embedding.credential_id == "cred_fixed"


def test_migrate_keeps_embedding_fingerprint_when_base_url_was_unset() -> None:
    """Unset OPENROUTER_BASE_URL must not force Workspace reindex after migrate."""
    env_fallback = EnvAiFallbackView(
        llm_provider="openrouter",
        openrouter_model="openai/gpt-4o-mini",
        openrouter_base_url=None,
        openrouter_embedding_model="qwen/qwen3-embedding-8b",
    )
    empty_repo = FakeSystemAiProvidersRepository(
        credentials=FakeDeploymentCredentialStore()
    )
    before = ResolveDeploymentAiPurpose(
        providers=empty_repo,
        credential_store=empty_repo._credentials,
        env_fallback_enabled=True,
        env_fallback=env_fallback,
    ).execute("embedding")
    assert before.source == "env"
    assert before.base_url is None
    before_fp = processing_embedding_model_field(before)

    result, repo, creds = _migrate(
        _input(
            openrouter_base_url=None,
            openrouter_embedding_model="qwen/qwen3-embedding-8b",
            ollama_base_url=None,
            ollama_model=None,
        )
    )
    assert result.skipped is False
    after = ResolveDeploymentAiPurpose(
        providers=repo,
        credential_store=creds,
        env_fallback_enabled=True,
        env_fallback=env_fallback,
    ).execute("embedding")
    assert after.source == "sql"
    assert after.base_url == "https://openrouter.ai/api/v1"
    after_fp = processing_embedding_model_field(after)
    assert after_fp != before_fp
    assert before_fp in equivalent_embedding_model_identities(after_fp)
    assert after_fp in equivalent_embedding_model_identities(before_fp)


def test_preflight_skipped_openai_still_resolves_from_env_fallback() -> None:
    result, repo, creds = _migrate(
        _input(
            llm_provider="openai",
            openai_model="gpt-4o-mini",
            openrouter_api_key="sk-openrouter-secret",
        )
    )
    assert result.skipped is True
    assert repo.cards == {}
    resolve = ResolveDeploymentAiPurpose(
        providers=repo,
        credential_store=creds,
        env_fallback_enabled=True,
        env_fallback=EnvAiFallbackView(
            llm_provider="openai",
            openai_model="gpt-4o-mini",
            openrouter_embedding_model="openai/text-embedding-3-small",
            openrouter_base_url="https://openrouter.ai/api/v1",
        ),
    )
    chat = resolve.execute("chat")
    assert chat.source == "env"
    assert chat.provider == "openai"
    assert chat.model_id == "gpt-4o-mini"
