"""Resolve deployment AI purposes from provider registry + defaults (#521/#527)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from application.providers.profiles import EnvAiFallbackView
from application.providers.resolve_deployment_ai import ResolveDeploymentAiPurpose
from domain.providers.credentials import CredentialStatus, DeploymentCredential
from domain.providers.errors import (
    ProfileActivationError,
    ProfileCredentialError,
    ProfileNotFoundError,
    ProfileValidationError,
    PromoteDeploymentAiError,
)
from domain.providers.defaults_eligibility import is_eligible_for_default
from domain.providers.system_ai_providers import (
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
)


@dataclass
class FakeDeploymentCredentialStore:
    rows: dict[str, DeploymentCredential] = field(default_factory=dict)

    def insert_active(self, **kwargs):  # pragma: no cover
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
class FakeProvidersRepository:
    cards: dict[str, ProviderCardView] = field(default_factory=dict)
    models: dict[tuple[str, str], ProviderModelView] = field(default_factory=dict)
    defaults: SystemAiDefaults = field(
        default_factory=lambda: SystemAiDefaults(
            chat_provider=None,
            chat_model=None,
            embedding_provider=None,
            embedding_model=None,
        )
    )

    def list_provider_cards(self) -> tuple[ProviderCardView, ...]:
        return tuple(self.cards.values())

    def get_provider_card(self, provider: str) -> ProviderCardView | None:
        return self.cards.get(provider)

    def list_models(self, provider: str) -> tuple[ProviderModelView, ...]:
        return tuple(m for (p, _), m in self.models.items() if p == provider)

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

    def save_defaults(self, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def upsert_openrouter(self, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def upsert_ollama(self, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def enable_provider(self, provider: str):  # pragma: no cover
        raise NotImplementedError

    def disable_provider(self, provider: str):  # pragma: no cover
        raise NotImplementedError

    def revoke_provider(self, provider: str):  # pragma: no cover
        raise NotImplementedError

    def rotate_provider_key(self, provider: str, **kwargs):  # pragma: no cover
        raise NotImplementedError

    def set_model_enabled(self, provider: str, model_id: str, *, enabled: bool):  # pragma: no cover
        raise NotImplementedError

    def remove_model(self, provider: str, model_id: str) -> None:  # pragma: no cover
        raise NotImplementedError


def _active(provider: str = "openrouter", credential_id: str = "cred_or") -> DeploymentCredential:
    return DeploymentCredential(
        credential_id=credential_id,
        provider=provider,
        key_hint="cret",
        status=CredentialStatus.ACTIVE,
        encryption_key_version=1,
        created_by="usr_admin",
        created_at="t",
        updated_at="t",
    )


def _card(
    provider: str = "openrouter",
    *,
    status: str = "active",
    base_url: str | None = "https://openrouter.ai/api/v1",
) -> ProviderCardView:
    return ProviderCardView(
        provider=provider,  # type: ignore[arg-type]
        display_name=provider,
        status=status,  # type: ignore[arg-type]
        base_url=base_url,
        request_timeout=30.0,
        probe_timeout=None,
        credential_key_hint="cret",
        credential_status="active",
        available_model_count=0,
        allowed_model_count=0,
        supports_embeddings=True,
    )


def _model(
    provider: str,
    model_id: str,
    *,
    supports_chat: bool = True,
    supports_embedding: bool = False,
    enabled: bool = True,
    capability_status: str = "verified",
    availability: str = "available",
) -> ProviderModelView:
    return ProviderModelView(
        provider=provider,  # type: ignore[arg-type]
        model_id=model_id,
        display_name=model_id,
        via_label=f"via {provider}",
        supports_chat=supports_chat,
        supports_embedding=supports_embedding,
        capability_status=capability_status,  # type: ignore[arg-type]
        enabled=enabled,
        updated_at="t",
        availability=availability,  # type: ignore[arg-type]
    )


def _providers(
    *,
    chat_provider: str | None = "openrouter",
    chat_model: str | None = "model-a",
    embedding_provider: str | None = "openrouter",
    embedding_model: str | None = "embed-a",
    judge_provider: str | None = None,
    judge_model: str | None = None,
    chat_models: tuple[str, ...] = ("model-a", "model-b"),
    embedding_models: tuple[str, ...] = ("embed-a",),
    card_status: str = "active",
    judge_model_enabled: bool = True,
) -> FakeProvidersRepository:
    cards: dict[str, ProviderCardView] = {}
    models: dict[tuple[str, str], ProviderModelView] = {}
    if chat_provider:
        cards[chat_provider] = _card(chat_provider, status=card_status)
        for mid in chat_models:
            models[(chat_provider, mid)] = _model(chat_provider, mid, supports_chat=True)
    if embedding_provider:
        cards.setdefault(
            embedding_provider, _card(embedding_provider, status=card_status)
        )
        for mid in embedding_models:
            key = (embedding_provider, mid)
            existing = models.get(key)
            if existing is None:
                models[key] = _model(
                    embedding_provider,
                    mid,
                    supports_chat=False,
                    supports_embedding=True,
                )
            else:
                models[key] = _model(
                    embedding_provider,
                    mid,
                    supports_chat=existing.supports_chat,
                    supports_embedding=True,
                    enabled=existing.enabled,
                )
    if judge_provider and judge_model:
        cards.setdefault(judge_provider, _card(judge_provider, status=card_status))
        key = (judge_provider, judge_model)
        existing = models.get(key)
        if existing is None:
            models[key] = _model(
                judge_provider,
                judge_model,
                supports_chat=True,
                enabled=judge_model_enabled,
            )
        else:
            models[key] = _model(
                judge_provider,
                judge_model,
                supports_chat=True,
                supports_embedding=existing.supports_embedding,
                enabled=judge_model_enabled,
            )
    return FakeProvidersRepository(
        cards=cards,
        models=models,
        defaults=SystemAiDefaults(
            chat_provider=chat_provider,  # type: ignore[arg-type]
            chat_model=chat_model,
            embedding_provider=embedding_provider,  # type: ignore[arg-type]
            embedding_model=embedding_model,
            judge_provider=judge_provider,  # type: ignore[arg-type]
            judge_model=judge_model,
        ),
    )


def _env() -> EnvAiFallbackView:
    return EnvAiFallbackView(
        llm_provider="openrouter",
        openrouter_model="env-chat",
        openrouter_base_url=None,
        openrouter_embedding_model="env-embed",
        openrouter_rewrite_model="env-rewrite",
    )


def _resolver(
    *,
    providers: FakeProvidersRepository | None = None,
    creds: FakeDeploymentCredentialStore | None = None,
    env_fallback_enabled: bool = False,
    env_fallback: EnvAiFallbackView | None = None,
    promotion_ready: bool = True,
) -> ResolveDeploymentAiPurpose:
    """Build resolver. env_fallback_* args are retained only so legacy call sites compile; #531 ignores them."""
    del env_fallback_enabled, env_fallback
    credential_store = creds or FakeDeploymentCredentialStore(
        rows={"cred_or": _active()}
    )

    def ensure_ready() -> None:
        if not promotion_ready:
            raise PromoteDeploymentAiError("promotion incomplete")

    return ResolveDeploymentAiPurpose(
        providers=providers if providers is not None else _providers(),
        credential_store=credential_store,
        ensure_promotion_ready=ensure_ready,
    )


def test_chat_and_rewrite_share_validated_selection() -> None:
    resolve = _resolver()
    chat = resolve.execute("chat")
    rewrite = resolve.execute("rewrite")
    assert chat.purpose == "chat"
    assert rewrite.purpose == "rewrite"
    assert chat.provider == rewrite.provider == "openrouter"
    assert chat.model_id == rewrite.model_id == "model-a"
    assert chat.base_url == rewrite.base_url
    assert chat.credential_id == rewrite.credential_id == "cred_or"
    assert chat.parameters == rewrite.parameters == {}
    assert chat.source == rewrite.source == "sql"


def test_embedding_uses_registry_embedding_provider_and_model() -> None:
    resolve = _resolver()
    embedding = resolve.execute("embedding")
    assert embedding.purpose == "embedding"
    assert embedding.provider == "openrouter"
    assert embedding.model_id == "embed-a"
    assert embedding.credential_id == "cred_or"
    assert embedding.source == "sql"


def test_judge_unset_fails_closed_with_settings_error() -> None:
    resolve = _resolver()
    with pytest.raises(ProfileNotFoundError, match="Configure the default Judge"):
        resolve.execute("judge")


def test_judge_resolves_from_settings_for_any_caller() -> None:
    resolve = _resolver(
        providers=_providers(
            judge_provider="openrouter",
            judge_model="model-a",
        )
    )
    first = resolve.execute("judge")
    second = resolve.execute("judge")
    assert first.purpose == second.purpose == "judge"
    assert first.provider == second.provider == "openrouter"
    assert first.model_id == second.model_id == "model-a"
    assert first.source == second.source == "sql"
    assert first.credential_id == "cred_or"


def test_judge_ineligible_fails_closed_without_breaking_chat() -> None:
    resolve = _resolver(
        providers=_providers(
            judge_provider="openrouter",
            judge_model="model-b",
            judge_model_enabled=False,
        )
    )
    with pytest.raises(ProfileActivationError, match="no longer eligible"):
        resolve.execute("judge")
    chat = resolve.execute("chat")
    assert chat.model_id == "model-a"
    embedding = resolve.execute("embedding")
    assert embedding.model_id == "embed-a"


def test_preferred_chat_model_in_allowlist() -> None:
    resolve = _resolver()
    chat = resolve.execute("chat", preferred_chat_model="model-b")
    rewrite = resolve.execute("rewrite", preferred_chat_model="model-b")
    assert chat.model_id == rewrite.model_id == "model-b"


def test_preferred_chat_model_outside_allowlist_fails_closed() -> None:
    resolve = _resolver()
    with pytest.raises(ProfileValidationError):
        resolve.execute("chat", preferred_chat_model="not-allowed")


def test_inactive_credential_fails_closed_without_env_fallthrough() -> None:
    inactive = DeploymentCredential(
        credential_id="cred_or",
        provider="openrouter",
        key_hint="cret",
        status=CredentialStatus.DISABLED,
        encryption_key_version=1,
        created_by="usr_admin",
        created_at="t",
        updated_at="t",
    )
    creds = FakeDeploymentCredentialStore(rows={"cred_or": inactive})
    resolve = _resolver(
        creds=creds,
        env_fallback_enabled=True,
        env_fallback=_env(),
    )
    with pytest.raises(ProfileCredentialError):
        resolve.execute("chat")


def test_missing_credential_fails_closed() -> None:
    resolve = _resolver(creds=FakeDeploymentCredentialStore(rows={}))
    with pytest.raises(ProfileCredentialError):
        resolve.execute("chat")


def test_credential_provider_mismatch_fails_closed() -> None:
    creds = FakeDeploymentCredentialStore(
        rows={
            "cred_oa": DeploymentCredential(
                credential_id="cred_oa",
                provider="openai",
                key_hint="cret",
                status=CredentialStatus.ACTIVE,
                encryption_key_version=1,
                created_by="usr_admin",
                created_at="t",
                updated_at="t",
            )
        }
    )
    resolve = _resolver(creds=creds)
    with pytest.raises(ProfileCredentialError):
        resolve.execute("chat")


def test_unsupported_provider_fails_closed() -> None:
    resolve = _resolver(
        providers=_providers(chat_provider="not-a-provider", chat_model="model-a")
    )
    with pytest.raises(ProfileActivationError):
        resolve.execute("chat")


def test_blank_default_chat_model_fails_closed_when_registry_present() -> None:
    resolve = _resolver(
        providers=_providers(chat_provider="openrouter", chat_model=None),
        env_fallback_enabled=True,
        env_fallback=_env(),
    )
    with pytest.raises(ProfileNotFoundError):
        resolve.execute("chat")


def test_partial_defaults_do_not_mix_sql_and_env() -> None:
    """Chat from registry + unset embedding must not fall through to env."""
    resolve = _resolver(
        providers=_providers(
            chat_provider="openrouter",
            chat_model="model-a",
            embedding_provider=None,
            embedding_model=None,
        ),
        env_fallback_enabled=True,
        env_fallback=_env(),
    )
    chat = resolve.execute("chat")
    assert chat.source == "sql"
    assert chat.model_id == "model-a"
    with pytest.raises(ProfileNotFoundError):
        resolve.execute("embedding")


def test_default_chat_model_must_be_in_allowlist() -> None:
    resolve = _resolver(
        providers=_providers(
            chat_model="model-z",
            chat_models=("model-a",),
            embedding_provider=None,
            embedding_model=None,
        )
    )
    with pytest.raises(ProfileValidationError):
        resolve.execute("chat")


def test_embedding_requires_active_provider_credential() -> None:
    creds = FakeDeploymentCredentialStore(rows={})
    resolve = _resolver(creds=creds)
    with pytest.raises(ProfileCredentialError, match="openrouter"):
        resolve.execute("embedding")


def test_inactive_provider_card_fails_closed() -> None:
    resolve = _resolver(providers=_providers(card_status="disabled"))
    with pytest.raises(ProfileActivationError):
        resolve.execute("chat")


def test_incomplete_promotion_fails_closed_before_resolution() -> None:
    resolve = _resolver(promotion_ready=False)
    with pytest.raises(PromoteDeploymentAiError):
        resolve.execute("chat")


def test_incomplete_promotion_blocks_env_fallback() -> None:
    resolve = _resolver(
        providers=_providers(
            chat_provider=None,
            chat_model=None,
            embedding_provider=None,
            embedding_model=None,
        ),
        env_fallback_enabled=True,
        env_fallback=_env(),
        promotion_ready=False,
    )
    with pytest.raises(PromoteDeploymentAiError):
        resolve.execute("chat")


def test_enabled_env_fallback_fails_closed_when_defaults_absent() -> None:
    """#531: even with valid legacy env + fallback enabled, no SQL → fail closed."""
    resolve = _resolver(
        providers=_providers(
            chat_provider=None,
            chat_model=None,
            embedding_provider=None,
            embedding_model=None,
        ),
        env_fallback_enabled=True,
        env_fallback=_env(),
    )
    with pytest.raises(ProfileNotFoundError, match="profile not found"):
        resolve.execute("chat")
    with pytest.raises(ProfileNotFoundError, match="profile not found"):
        resolve.execute("rewrite")
    with pytest.raises(ProfileNotFoundError, match="profile not found"):
        resolve.execute("embedding")
    with pytest.raises(ProfileNotFoundError, match="Configure the default Judge"):
        resolve.execute("judge")


def test_env_fallback_disabled_fails_when_defaults_absent() -> None:
    resolve = _resolver(
        providers=_providers(
            chat_provider=None,
            chat_model=None,
            embedding_provider=None,
            embedding_model=None,
        ),
        env_fallback_enabled=False,
        env_fallback=_env(),
    )
    with pytest.raises(ProfileNotFoundError, match="profile not found"):
        resolve.execute("chat")


def test_defaults_present_ignores_env_fallback() -> None:
    resolve = _resolver(
        env_fallback_enabled=True,
        env_fallback=_env(),
    )
    chat = resolve.execute("chat")
    assert chat.source == "sql"
    assert chat.model_id == "model-a"
    assert chat.source != "env"


def test_resolved_profile_has_no_secret_material() -> None:
    resolve = _resolver()
    chat = resolve.execute("chat")
    text = repr(chat)
    assert "sk-" not in text
    assert "api_key" not in text.lower()
    assert not hasattr(chat, "secret")
    assert chat.credential_id == "cred_or"


def test_configuration_requires_attention_fails_closed() -> None:
    providers = _providers()
    providers.defaults = SystemAiDefaults(
        chat_provider="openrouter",
        chat_model="model-a",
        embedding_provider="openrouter",
        embedding_model="embed-a",
        configuration_requires_attention=True,
    )
    resolve = _resolver(
        providers=providers,
        env_fallback_enabled=True,
        env_fallback=_env(),
    )
    with pytest.raises(ProfileActivationError, match="requires attention"):
        resolve.execute("chat")
    with pytest.raises(ProfileActivationError, match="requires attention"):
        resolve.execute("embedding")


def test_unavailable_models_are_excluded_from_resolution_allowlist() -> None:
    providers = _providers(
        chat_models=("model-a", "model-b"),
        embedding_models=("embed-a",),
    )
    providers.models[("openrouter", "model-a")] = _model(
        "openrouter",
        "model-a",
        supports_chat=True,
        availability="unavailable",
    )
    providers.models[("openrouter", "embed-a")] = _model(
        "openrouter",
        "embed-a",
        supports_chat=False,
        supports_embedding=True,
        availability="unavailable",
    )
    resolve = _resolver(providers=providers)
    with pytest.raises(ProfileValidationError, match="default_chat_model"):
        resolve.execute("chat")
    with pytest.raises(ProfileValidationError, match="embedding_model"):
        resolve.execute("embedding")


def test_refresh_marks_unavailable_fails_closed_with_sql_registry(
    tmp_path,
) -> None:
    from pathlib import Path

    from domain.providers.model_capabilities import ModelCapability
    from infrastructure.providers.secret_crypto import SecretCrypto
    from infrastructure.providers.sql_deployment_store import (
        SqlDeploymentCredentialStore,
    )
    from infrastructure.providers.sql_system_ai_providers import (
        SqlSystemAiProvidersRepository,
    )
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    catalog = Path(tmp_path) / "catalog.sqlite"
    crypto = SecretCrypto(master_key=b"\x44" * 32, key_version=1)
    providers = SqlSystemAiProvidersRepository(catalog, crypto=crypto)
    creds = SqlDeploymentCredentialStore(catalog, crypto=crypto)
    providers.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=30.0,
        api_key="sk-test-refresh-unavailable",
        actor_user_id="usr_admin",
    )
    seed_catalog_models(
        providers,
        "openrouter",
        [
            ("openai/chat-a", frozenset({ModelCapability.CHAT})),
            ("openai/embed-a", frozenset({ModelCapability.EMBEDDING})),
        ],
        enabled=True,
    )
    providers.save_defaults(
        chat_provider="openrouter",
        chat_model="openai/chat-a",
        embedding_provider="openrouter",
        embedding_model="openai/embed-a",
    )
    assert providers.get_defaults().configuration_requires_attention is False

    # Catalog refresh drops both defaults from the snapshot.
    seed_catalog_models(
        providers,
        "openrouter",
        [("openai/chat-b", frozenset({ModelCapability.CHAT}))],
        enabled=False,
    )
    assert providers.get_defaults().configuration_requires_attention is True

    resolve = ResolveDeploymentAiPurpose(
        providers=providers,
        credential_store=creds,
        ensure_promotion_ready=lambda: None,
    )
    with pytest.raises(ProfileActivationError, match="requires attention"):
        resolve.execute("chat")
    with pytest.raises(ProfileActivationError, match="requires attention"):
        resolve.execute("embedding")
