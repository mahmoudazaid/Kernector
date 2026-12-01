"""Resolve deployment AI purposes from SystemAiConfiguration (#521)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from application.providers.profiles import EnvAiFallbackView
from application.providers.resolve_deployment_ai import ResolveDeploymentAiPurpose
from domain.providers.credentials import CredentialStatus, DeploymentCredential
from domain.providers.errors import (
    JudgePurposeUnavailableError,
    ProfileActivationError,
    ProfileCredentialError,
    ProfileNotFoundError,
    ProfileValidationError,
    PromoteDeploymentAiError,
)
from domain.providers.system_ai import SystemAiConfiguration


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
class FakeConfigStore:
    row: SystemAiConfiguration | None = None

    def get(self) -> SystemAiConfiguration | None:
        return self.row

    def upsert(self, **kwargs):  # pragma: no cover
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


def _cfg(**overrides: object) -> SystemAiConfiguration:
    base = dict(
        primary_provider="openrouter",
        provider_base_url=None,
        credential_id="cred_or",
        default_chat_model="model-a",
        allowed_chat_models=("model-a", "model-b"),
        embedding_model="embed-a",
        provider_timeout=120.0,
        ollama_base_url=None,
        ollama_default_model=None,
        ollama_timeout=None,
        ollama_probe_timeout=None,
        created_at="t",
        updated_at="t",
    )
    base.update(overrides)
    return SystemAiConfiguration(**base)  # type: ignore[arg-type]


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
    cfg: SystemAiConfiguration | None = None,
    creds: FakeDeploymentCredentialStore | None = None,
    env_fallback_enabled: bool = False,
    env_fallback: EnvAiFallbackView | None = None,
    promotion_ready: bool = True,
) -> ResolveDeploymentAiPurpose:
    store = FakeConfigStore(row=cfg)
    credential_store = creds or FakeDeploymentCredentialStore(
        rows={"cred_or": _active()}
    )

    def ensure_ready() -> None:
        if not promotion_ready:
            raise PromoteDeploymentAiError("promotion incomplete")

    return ResolveDeploymentAiPurpose(
        config_store=store,
        credential_store=credential_store,
        env_fallback_enabled=env_fallback_enabled,
        env_fallback=env_fallback,
        ensure_promotion_ready=ensure_ready,
    )


def test_chat_and_rewrite_share_validated_selection() -> None:
    resolve = _resolver(cfg=_cfg())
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


def test_embedding_uses_system_embedding_and_openrouter_credential() -> None:
    resolve = _resolver(cfg=_cfg())
    embedding = resolve.execute("embedding")
    assert embedding.purpose == "embedding"
    assert embedding.provider == "openrouter"
    assert embedding.model_id == "embed-a"
    assert embedding.credential_id == "cred_or"
    assert embedding.source == "sql"


def test_judge_is_unavailable() -> None:
    resolve = _resolver(cfg=_cfg())
    with pytest.raises(JudgePurposeUnavailableError):
        resolve.execute("judge")


def test_preferred_chat_model_in_allowlist() -> None:
    resolve = _resolver(cfg=_cfg())
    chat = resolve.execute("chat", preferred_chat_model="model-b")
    rewrite = resolve.execute("rewrite", preferred_chat_model="model-b")
    assert chat.model_id == rewrite.model_id == "model-b"


def test_preferred_chat_model_outside_allowlist_fails_closed() -> None:
    resolve = _resolver(cfg=_cfg())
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
        cfg=_cfg(),
        creds=creds,
        env_fallback_enabled=True,
        env_fallback=_env(),
    )
    with pytest.raises(ProfileCredentialError):
        resolve.execute("chat")


def test_missing_credential_fails_closed() -> None:
    resolve = _resolver(
        cfg=_cfg(credential_id="cred_missing"),
        creds=FakeDeploymentCredentialStore(rows={"cred_or": _active()}),
    )
    with pytest.raises(ProfileCredentialError):
        resolve.execute("chat")


def test_credential_provider_mismatch_fails_closed() -> None:
    creds = FakeDeploymentCredentialStore(
        rows={
            "cred_or": DeploymentCredential(
                credential_id="cred_or",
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
    resolve = _resolver(cfg=_cfg(), creds=creds)
    with pytest.raises(ProfileCredentialError):
        resolve.execute("chat")


def test_unsupported_provider_fails_closed() -> None:
    resolve = _resolver(cfg=_cfg(primary_provider="not-a-provider"))
    with pytest.raises(ProfileActivationError):
        resolve.execute("chat")


def test_blank_default_chat_model_fails_closed() -> None:
    resolve = _resolver(cfg=_cfg(default_chat_model=""))
    with pytest.raises((ProfileValidationError, ProfileActivationError)):
        resolve.execute("chat")


def test_default_chat_model_must_be_in_allowlist() -> None:
    resolve = _resolver(
        cfg=_cfg(default_chat_model="model-z", allowed_chat_models=("model-a",))
    )
    with pytest.raises(ProfileValidationError):
        resolve.execute("chat")


def test_embedding_requires_active_openrouter_credential() -> None:
    creds = FakeDeploymentCredentialStore(
        rows={
            "cred_or": _active(),
            "cred_oa": _active(provider="openai", credential_id="cred_oa"),
        }
    )
    # Primary is openai with its credential; no active openrouter for embedding.
    creds.rows.pop("cred_or")
    resolve = _resolver(
        cfg=_cfg(
            primary_provider="openai",
            credential_id="cred_oa",
            default_chat_model="gpt",
            allowed_chat_models=("gpt",),
        ),
        creds=creds,
    )
    with pytest.raises(ProfileCredentialError, match="openrouter"):
        resolve.execute("embedding")


def test_incomplete_promotion_fails_closed_before_resolution() -> None:
    resolve = _resolver(cfg=_cfg(), promotion_ready=False)
    with pytest.raises(PromoteDeploymentAiError):
        resolve.execute("chat")


def test_incomplete_promotion_blocks_env_fallback() -> None:
    resolve = _resolver(
        cfg=None,
        env_fallback_enabled=True,
        env_fallback=_env(),
        promotion_ready=False,
    )
    with pytest.raises(PromoteDeploymentAiError):
        resolve.execute("chat")


def test_env_fallback_when_config_absent_and_enabled() -> None:
    resolve = _resolver(
        cfg=None,
        env_fallback_enabled=True,
        env_fallback=_env(),
    )
    chat = resolve.execute("chat")
    rewrite = resolve.execute("rewrite")
    embedding = resolve.execute("embedding")
    assert chat.source == "env"
    assert chat.model_id == "env-chat"
    # v1: rewrite inherits chat selection even on env path (not rewrite-specific env model)
    assert rewrite.model_id == chat.model_id
    assert rewrite.provider == chat.provider
    assert embedding.model_id == "env-embed"
    assert embedding.source == "env"
    with pytest.raises(JudgePurposeUnavailableError):
        resolve.execute("judge")


def test_env_fallback_disabled_fails_when_config_absent() -> None:
    resolve = _resolver(cfg=None, env_fallback_enabled=False, env_fallback=_env())
    with pytest.raises(ProfileNotFoundError):
        resolve.execute("chat")


def test_config_present_ignores_env_fallback() -> None:
    resolve = _resolver(
        cfg=_cfg(),
        env_fallback_enabled=True,
        env_fallback=_env(),
    )
    chat = resolve.execute("chat")
    assert chat.source == "sql"
    assert chat.model_id == "model-a"


def test_resolved_profile_has_no_secret_material() -> None:
    resolve = _resolver(cfg=_cfg())
    chat = resolve.execute("chat")
    text = repr(chat)
    assert "sk-" not in text
    assert "api_key" not in text.lower()
    assert not hasattr(chat, "secret")
    assert chat.credential_id == "cred_or"
