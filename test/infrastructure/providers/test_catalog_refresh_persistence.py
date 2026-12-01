"""Catalog refresh persistence — LKG, availability, attention (#533)."""

from __future__ import annotations

from pathlib import Path

import pytest

from domain.providers.errors import ProfileConflictError, ProfileValidationError
from domain.providers.model_capabilities import ModelCapability, ProviderModelDescriptor
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_providers import SqlSystemAiProvidersRepository


def _repo(path: Path) -> SqlSystemAiProvidersRepository:
    return SqlSystemAiProvidersRepository(
        path, crypto=SecretCrypto(master_key=b"\x77" * 32, key_version=1)
    )


def _desc(
    model_id: str, *caps: ModelCapability
) -> ProviderModelDescriptor:
    return ProviderModelDescriptor(
        provider_id="openrouter",
        model_id=model_id,
        display_name=model_id,
        capabilities=frozenset(caps),
        capability_status="verified",
        source="openrouter:models",
    )


def test_complete_success_marks_missing_unavailable_and_preserves_enabled(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="sk-test",
        actor_user_id="u1",
    )
    repo.add_model("openrouter", model_id="keep/model", display_name=None)
    repo.add_model("openrouter", model_id="gone/model", display_name=None)
    repo.set_model_enabled("openrouter", "keep/model", enabled=False)
    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    repo.apply_catalog_refresh(
        provider_id="openrouter",
        snapshot=(_desc("keep/model", ModelCapability.CHAT),),
        verified_at="2026-01-02T00:00:00+00:00",
        expected=fingerprint,
    )
    models = {m.model_id: m for m in repo.list_models("openrouter")}
    assert models["keep/model"].availability == "available"
    assert models["keep/model"].enabled is False
    assert models["keep/model"].capability_status == "verified"
    assert models["gone/model"].availability == "unavailable"
    assert models["gone/model"].capability_status == "unverified"


def test_catalog_discovery_inserts_disabled_and_does_not_reallowlist_removed(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="sk-test",
        actor_user_id="u1",
    )
    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    snapshot = tuple(
        _desc(f"v/m{i}", ModelCapability.CHAT) for i in range(5)
    )
    repo.apply_catalog_refresh(
        provider_id="openrouter",
        snapshot=snapshot,
        verified_at="2026-01-02T00:00:00+00:00",
        expected=fingerprint,
    )
    models = {m.model_id: m for m in repo.list_models("openrouter")}
    assert len(models) == 5
    assert all(not model.enabled for model in models.values())
    card = repo.get_provider_card("openrouter")
    assert card is not None
    assert card.allowed_model_count == 0

    repo.set_model_enabled("openrouter", "v/m0", enabled=True)
    repo.set_model_enabled("openrouter", "v/m3", enabled=True)
    card = repo.get_provider_card("openrouter")
    assert card is not None
    assert card.allowed_model_count == 2
    repo.remove_model("openrouter", "v/m3")
    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    repo.apply_catalog_refresh(
        provider_id="openrouter",
        snapshot=snapshot,
        verified_at="2026-01-03T00:00:00+00:00",
        expected=fingerprint,
    )
    models = {m.model_id: m for m in repo.list_models("openrouter")}
    assert models["v/m0"].enabled is True
    assert models["v/m3"].enabled is False
    card = repo.get_provider_card("openrouter")
    assert card is not None
    assert card.allowed_model_count == 1


def test_mark_health_preserves_model_evidence(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="sk-test",
        actor_user_id="u1",
    )
    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    repo.apply_catalog_refresh(
        provider_id="openrouter",
        snapshot=(_desc("openai/gpt-4o", ModelCapability.CHAT),),
        verified_at="2026-01-02T00:00:00+00:00",
        expected=fingerprint,
    )
    before = repo.list_models("openrouter")[0]
    card = repo.mark_catalog_refresh_health(
        "openrouter", health="unavailable", attempted_at="2026-01-03T00:00:00+00:00"
    )
    assert card.catalog_refresh_health == "unavailable"
    after = repo.list_models("openrouter")[0]
    assert after.capability_status == before.capability_status
    assert after.availability == before.availability
    assert after.supports_chat == before.supports_chat


def test_stale_fingerprint_rejects_apply(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="sk-test",
        actor_user_id="u1",
    )
    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    repo.rotate_provider_key(
        "openrouter", api_key="sk-rotated", actor_user_id="u1"
    )
    with pytest.raises(ProfileConflictError, match="changed"):
        repo.apply_catalog_refresh(
            provider_id="openrouter",
            snapshot=(_desc("openai/gpt-4o", ModelCapability.CHAT),),
            verified_at="2026-01-02T00:00:00+00:00",
            expected=fingerprint,
        )


def test_successful_refresh_sets_attention_when_default_unfit(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="sk-test",
        actor_user_id="u1",
    )
    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    repo.apply_catalog_refresh(
        provider_id="openrouter",
        snapshot=(
            _desc("chat/model", ModelCapability.CHAT),
            _desc("embed/model", ModelCapability.EMBEDDING),
        ),
        verified_at="2026-01-02T00:00:00+00:00",
        expected=fingerprint,
    )
    repo.set_model_enabled("openrouter", "chat/model", enabled=True)
    repo.set_model_enabled("openrouter", "embed/model", enabled=True)
    repo.save_defaults(
        chat_provider="openrouter",
        chat_model="chat/model",
        embedding_provider="openrouter",
        embedding_model="embed/model",
    )
    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    defaults = repo.apply_catalog_refresh(
        provider_id="openrouter",
        snapshot=(_desc("other/chat", ModelCapability.CHAT),),
        verified_at="2026-01-03T00:00:00+00:00",
        expected=fingerprint,
    )
    assert defaults.configuration_requires_attention is True
    assert repo.get_defaults().chat_model == "chat/model"
    # Admin may still save a valid corrective replacement.
    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    repo.apply_catalog_refresh(
        provider_id="openrouter",
        snapshot=(
            _desc("other/chat", ModelCapability.CHAT),
            _desc("embed/model", ModelCapability.EMBEDDING),
        ),
        verified_at="2026-01-04T00:00:00+00:00",
        expected=fingerprint,
    )
    repo.set_model_enabled("openrouter", "other/chat", enabled=True)
    repo.set_model_enabled("openrouter", "embed/model", enabled=True)
    saved = repo.save_defaults(
        chat_provider="openrouter",
        chat_model="other/chat",
        embedding_provider="openrouter",
        embedding_model="embed/model",
    )
    assert saved.configuration_requires_attention is False


def test_refresh_then_add_model_allowlists_discovered_for_eligible(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="sk-test",
        actor_user_id="u1",
    )
    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    repo.apply_catalog_refresh(
        provider_id="openrouter",
        snapshot=(
            _desc("openai/gpt-4o", ModelCapability.CHAT),
            _desc("openai/text-embedding-3-small", ModelCapability.EMBEDDING),
        ),
        verified_at="2026-01-02T00:00:00+00:00",
        expected=fingerprint,
    )
    models = {m.model_id: m for m in repo.list_models("openrouter")}
    assert models["openai/gpt-4o"].enabled is False
    assert models["openai/text-embedding-3-small"].enabled is False
    assert models["openai/gpt-4o"].capability_status == "verified"
    assert (
        repo.list_eligible_default_models("openrouter", purpose="chat") == ()
    )
    assert (
        repo.list_eligible_default_models("openrouter", purpose="embedding")
        == ()
    )

    chat = repo.add_model(
        "openrouter", model_id="openai/gpt-4o", display_name=None
    )
    embed = repo.add_model(
        "openrouter",
        model_id="openai/text-embedding-3-small",
        display_name=None,
    )
    assert chat.enabled is True
    assert chat.capability_status == "verified"
    assert chat.supports_chat is True
    assert embed.enabled is True
    assert embed.capability_status == "verified"
    assert embed.supports_embedding is True
    assert {
        m.model_id
        for m in repo.list_eligible_default_models("openrouter", purpose="chat")
    } == {"openai/gpt-4o"}
    assert {
        m.model_id
        for m in repo.list_eligible_default_models(
            "openrouter", purpose="embedding"
        )
    } == {"openai/text-embedding-3-small"}
    with pytest.raises(ProfileValidationError, match="already allowed"):
        repo.add_model("openrouter", model_id="openai/gpt-4o", display_name=None)


def test_manual_model_stays_unverified(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="sk-test",
        actor_user_id="u1",
    )
    model = repo.add_model(
        "openrouter", model_id="manual/model", display_name="Manual"
    )
    assert model.capability_status == "unverified"
    assert model.supports_chat is False
    assert model.capability_source is None
    with pytest.raises(ProfileValidationError, match="unverified"):
        repo.save_defaults(
            chat_provider="openrouter",
            chat_model="manual/model",
            embedding_provider=None,
            embedding_model=None,
        )
