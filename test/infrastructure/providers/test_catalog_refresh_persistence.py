"""Catalog refresh persistence — LKG, availability, attention (#533/#549)."""

from __future__ import annotations

from pathlib import Path

import pytest

from domain.providers.catalog_policy import (
    OLLAMA_CATALOG_POLICY,
    OPENROUTER_CATALOG_POLICY,
    CatalogReconcilePolicy,
)
from domain.providers.errors import ProfileConflictError, ProfileValidationError
from domain.providers.model_capabilities import ModelCapability, ProviderModelDescriptor
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_providers import SqlSystemAiProvidersRepository


def _repo(path: Path) -> SqlSystemAiProvidersRepository:
    return SqlSystemAiProvidersRepository(
        path, crypto=SecretCrypto(master_key=b"\x77" * 32, key_version=1)
    )


def _desc(
    model_id: str,
    *caps: ModelCapability,
    provider_id: str = "openrouter",
    source: str = "openrouter:models",
    capability_status: str = "verified",
) -> ProviderModelDescriptor:
    return ProviderModelDescriptor(
        provider_id=provider_id,
        model_id=model_id,
        display_name=model_id,
        capabilities=frozenset(caps),
        capability_status=capability_status,  # type: ignore[arg-type]
        source=source,
    )


def _apply(
    repo: SqlSystemAiProvidersRepository,
    *,
    provider_id: str,
    snapshot: tuple[ProviderModelDescriptor, ...],
    verified_at: str,
    policy: CatalogReconcilePolicy,
):
    fingerprint = repo.get_connection_fingerprint(provider_id)
    assert fingerprint is not None
    return repo.apply_catalog_refresh(
        provider_id=provider_id,
        snapshot=snapshot,
        verified_at=verified_at,
        expected=fingerprint,
        policy=policy,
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
    from test.infrastructure.providers.catalog_refresh_fixture import (
        seed_catalog_models,
    )

    seed_catalog_models(
        repo,
        "openrouter",
        [
            ("keep/model", frozenset({ModelCapability.CHAT})),
            ("gone/model", frozenset({ModelCapability.CHAT})),
        ],
        enabled=True,
    )
    repo.set_model_enabled("openrouter", "keep/model", enabled=False)
    fingerprint = repo.get_connection_fingerprint("openrouter")
    assert fingerprint is not None
    repo.apply_catalog_refresh(
        provider_id="openrouter",
        snapshot=(_desc("keep/model", ModelCapability.CHAT),),
        verified_at="2026-01-02T00:00:00+00:00",
        expected=fingerprint,
        policy=OPENROUTER_CATALOG_POLICY,
    )
    models = {m.model_id: m for m in repo.list_models("openrouter")}
    assert models["keep/model"].availability == "available"
    assert models["keep/model"].enabled is False
    assert models["keep/model"].capability_status == "verified"
    assert models["gone/model"].availability == "unavailable"
    assert models["gone/model"].capability_status == "verified"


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
        policy=OPENROUTER_CATALOG_POLICY,
    )
    models = {m.model_id: m for m in repo.list_models("openrouter")}
    assert len(models) == 5
    assert all(not model.enabled for model in models.values())
    card = repo.get_provider_card("openrouter")
    assert card is not None
    assert card.available_model_count >= 1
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
        policy=OPENROUTER_CATALOG_POLICY,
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
        policy=OPENROUTER_CATALOG_POLICY,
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
        "openrouter", api_key="test-rotated-key", actor_user_id="u1"
    )
    with pytest.raises(ProfileConflictError, match="changed"):
        repo.apply_catalog_refresh(
            provider_id="openrouter",
            snapshot=(_desc("openai/gpt-4o", ModelCapability.CHAT),),
            verified_at="2026-01-02T00:00:00+00:00",
            expected=fingerprint,
            policy=OPENROUTER_CATALOG_POLICY,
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
        policy=OPENROUTER_CATALOG_POLICY,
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
        policy=OPENROUTER_CATALOG_POLICY,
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
        policy=OPENROUTER_CATALOG_POLICY,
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


def test_refresh_then_set_model_enabled_allowlists_discovered_for_eligible(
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
        policy=OPENROUTER_CATALOG_POLICY,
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

    chat = repo.set_model_enabled(
        "openrouter", "openai/gpt-4o", enabled=True
    )
    embed = repo.set_model_enabled(
        "openrouter", "openai/text-embedding-3-small", enabled=True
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
    already = repo.set_model_enabled(
        "openrouter", "openai/gpt-4o", enabled=True
    )
    assert already.enabled is True


def test_set_model_enabled_toggles_allowlist_without_wiping_evidence(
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
            _desc("vendor/unverified-skip", ModelCapability.CHAT),
        ),
        verified_at="2026-01-02T00:00:00+00:00",
        expected=fingerprint,
        policy=OPENROUTER_CATALOG_POLICY,
    )
    # Force one row unavailable + one manually unverified for eligibility gates.
    with repo._connect(write=True) as connection:  # noqa: SLF001
        connection.execute(
            "UPDATE deployment_ai_provider_models SET availability = 'unavailable' "
            "WHERE provider = ? AND model_id = ?",
            ("openrouter", "openai/gpt-4o"),
        )
        connection.execute(
            "UPDATE deployment_ai_provider_models SET capability_status = 'unverified', "
            "supports_chat = 0, supports_embedding = 0, capability_source = NULL, "
            "verified_at = NULL WHERE provider = ? AND model_id = ?",
            ("openrouter", "vendor/unverified-skip"),
        )

    embed = repo.set_model_enabled(
        "openrouter", "openai/text-embedding-3-small", enabled=True
    )
    assert embed.enabled is True
    assert embed.capability_status == "verified"
    assert embed.supports_embedding is True
    assert embed.capability_source == "openrouter:models"
    assert embed.verified_at == "2026-01-02T00:00:00+00:00"
    assert {
        m.model_id
        for m in repo.list_eligible_default_models(
            "openrouter", purpose="embedding"
        )
    } == {"openai/text-embedding-3-small"}

    disabled = repo.set_model_enabled(
        "openrouter", "openai/text-embedding-3-small", enabled=False
    )
    assert disabled.enabled is False
    assert disabled.capability_status == "verified"
    assert disabled.supports_embedding is True
    assert disabled.capability_source == "openrouter:models"
    assert (
        repo.list_eligible_default_models("openrouter", purpose="embedding")
        == ()
    )
    still_present = {
        m.model_id: m for m in repo.list_models("openrouter")
    }
    assert "openai/text-embedding-3-small" in still_present

    reenabled = repo.set_model_enabled(
        "openrouter", "openai/text-embedding-3-small", enabled=True
    )
    assert reenabled.enabled is True
    assert reenabled.capability_status == "verified"
    assert {
        m.model_id
        for m in repo.list_eligible_default_models(
            "openrouter", purpose="embedding"
        )
    } == {"openai/text-embedding-3-small"}

    unavailable = repo.set_model_enabled(
        "openrouter", "openai/gpt-4o", enabled=True
    )
    assert unavailable.enabled is True
    assert unavailable.availability == "unavailable"
    assert (
        repo.list_eligible_default_models("openrouter", purpose="chat") == ()
    )

    unverified = repo.set_model_enabled(
        "openrouter", "vendor/unverified-skip", enabled=True
    )
    assert unverified.enabled is True
    assert unverified.capability_status == "unverified"
    assert (
        repo.list_eligible_default_models("openrouter", purpose="chat") == ()
    )


def _ollama_desc(
    model_id: str,
    *caps: ModelCapability,
    capability_status: str = "verified",
    source: str | None = None,
) -> ProviderModelDescriptor:
    resolved_caps = caps or (ModelCapability.CHAT,)
    if capability_status == "unverified":
        resolved_caps = ()
    resolved_source = source or (
        "ollama:tags" if capability_status == "unverified" else "ollama:show"
    )
    return _desc(
        model_id,
        *resolved_caps,
        provider_id="ollama",
        source=resolved_source,
        capability_status=capability_status,
    )


def test_ollama_policy_inserts_enabled_and_hard_deletes_missing(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_ollama(
        display_name="Ollama",
        base_url="http://127.0.0.1:11434",
        request_timeout=60,
        probe_timeout=5,
    )
    _apply(
        repo,
        provider_id="ollama",
        snapshot=(_ollama_desc("keep"), _ollama_desc("gone")),
        verified_at="2026-01-02T00:00:00+00:00",
        policy=OLLAMA_CATALOG_POLICY,
    )
    models = {m.model_id: m for m in repo.list_models("ollama")}
    assert models["keep"].enabled is True
    assert models["gone"].enabled is True
    repo.set_model_enabled("ollama", "keep", enabled=False)
    _apply(
        repo,
        provider_id="ollama",
        snapshot=(_ollama_desc("keep"), _ollama_desc("new")),
        verified_at="2026-01-03T00:00:00+00:00",
        policy=OLLAMA_CATALOG_POLICY,
    )
    models = {m.model_id: m for m in repo.list_models("ollama")}
    assert "gone" not in models
    assert models["keep"].enabled is False
    assert models["new"].enabled is True
    assert models["new"].capability_source == "ollama:show"
    assert models["new"].capability_status == "verified"


def test_unverified_ollama_rows_persist_empty_caps_and_null_verified_at(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_ollama(
        display_name="Ollama",
        base_url="http://127.0.0.1:11434",
        request_timeout=60,
        probe_timeout=5,
    )
    _apply(
        repo,
        provider_id="ollama",
        snapshot=(
            _ollama_desc("chatty", ModelCapability.CHAT),
            _ollama_desc(
                "mystery",
                capability_status="unverified",
                source="ollama:show",
            ),
            _ollama_desc(
                "inventory-only",
                capability_status="unverified",
                source="ollama:tags",
            ),
        ),
        verified_at="2026-01-02T00:00:00+00:00",
        policy=OLLAMA_CATALOG_POLICY,
    )
    models = {m.model_id: m for m in repo.list_models("ollama")}
    assert models["chatty"].capability_status == "verified"
    assert models["chatty"].supports_chat is True
    assert models["chatty"].verified_at == "2026-01-02T00:00:00+00:00"
    assert models["chatty"].capability_source == "ollama:show"
    for mid in ("mystery", "inventory-only"):
        assert models[mid].capability_status == "unverified"
        assert models[mid].supports_chat is False
        assert models[mid].supports_embedding is False
        assert models[mid].verified_at is None
    assert models["mystery"].capability_source == "ollama:show"
    assert models["inventory-only"].capability_source == "ollama:tags"


def test_verified_to_unverified_transition_clears_caps_and_verified_at(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_ollama(
        display_name="Ollama",
        base_url="http://127.0.0.1:11434",
        request_timeout=60,
        probe_timeout=5,
    )
    _apply(
        repo,
        provider_id="ollama",
        snapshot=(_ollama_desc("flip", ModelCapability.CHAT, ModelCapability.EMBEDDING),),
        verified_at="2026-01-02T00:00:00+00:00",
        policy=OLLAMA_CATALOG_POLICY,
    )
    before = {m.model_id: m for m in repo.list_models("ollama")}["flip"]
    assert before.verified_at == "2026-01-02T00:00:00+00:00"
    assert before.supports_chat is True
    assert before.supports_embedding is True
    _apply(
        repo,
        provider_id="ollama",
        snapshot=(
            _ollama_desc(
                "flip",
                capability_status="unverified",
                source="ollama:tags",
            ),
        ),
        verified_at="2026-01-03T00:00:00+00:00",
        policy=OLLAMA_CATALOG_POLICY,
    )
    after = {m.model_id: m for m in repo.list_models("ollama")}["flip"]
    assert after.capability_status == "unverified"
    assert after.supports_chat is False
    assert after.supports_embedding is False
    assert after.verified_at is None
    assert after.capability_source == "ollama:tags"


def test_ollama_embedding_descriptor_persists_under_unchanged_policy(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_ollama(
        display_name="Ollama",
        base_url="http://127.0.0.1:11434",
        request_timeout=60,
        probe_timeout=5,
    )
    assert OLLAMA_CATALOG_POLICY.new_models_enabled is True
    assert OLLAMA_CATALOG_POLICY.missing_models == "hard_delete"
    _apply(
        repo,
        provider_id="ollama",
        snapshot=(
            _ollama_desc("nomic-embed", ModelCapability.EMBEDDING),
            _ollama_desc("llama3.2", ModelCapability.CHAT),
        ),
        verified_at="2026-01-02T00:00:00+00:00",
        policy=OLLAMA_CATALOG_POLICY,
    )
    models = {m.model_id: m for m in repo.list_models("ollama")}
    embed = models["nomic-embed"]
    assert embed.supports_embedding is True
    assert embed.supports_chat is False
    assert embed.capability_status == "verified"
    assert embed.capability_source == "ollama:show"
    assert embed.verified_at == "2026-01-02T00:00:00+00:00"
    assert embed.enabled is True
    assert models["llama3.2"].supports_chat is True
    assert models["llama3.2"].supports_embedding is False


def test_ollama_hard_delete_keeps_defaults_referenced_missing_as_unavailable(
    tmp_path: Path,
) -> None:
    """Match main `_discover_into`: swallow remove conflicts for defaults.

    Missing non-default rows are hard-deleted; defaults-protected missing rows
    stay and are soft-marked unavailable so attention can fire, while new
    snapshot models are still inserted and catalog health stamps success.
    """
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_ollama(
        display_name="Ollama",
        base_url="http://127.0.0.1:11434",
        request_timeout=60,
        probe_timeout=5,
    )
    _apply(
        repo,
        provider_id="ollama",
        snapshot=(
            _ollama_desc("default-model"),
            _ollama_desc("other"),
            _ollama_desc("orphan"),
        ),
        verified_at="2026-01-02T00:00:00+00:00",
        policy=OLLAMA_CATALOG_POLICY,
    )
    repo.save_defaults(
        chat_provider="ollama",
        chat_model="default-model",
        embedding_provider=None,
        embedding_model=None,
    )
    defaults = _apply(
        repo,
        provider_id="ollama",
        snapshot=(_ollama_desc("other"), _ollama_desc("brand-new")),
        verified_at="2026-01-03T00:00:00+00:00",
        policy=OLLAMA_CATALOG_POLICY,
    )
    models = {m.model_id: m for m in repo.list_models("ollama")}
    assert "orphan" not in models
    assert models["default-model"].availability == "unavailable"
    assert models["other"].availability == "available"
    assert models["brand-new"].enabled is True
    assert models["brand-new"].availability == "available"
    assert defaults.chat_model == "default-model"
    assert defaults.configuration_requires_attention is True
    card = repo.get_provider_card("ollama")
    assert card is not None
    assert card.catalog_refresh_health == "ok"
    assert card.catalog_refresh_succeeded_at == "2026-01-03T00:00:00+00:00"


def test_ollama_no_key_fingerprint_allows_apply(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_ollama(
        display_name="Ollama",
        base_url="http://127.0.0.1:11434",
        request_timeout=60,
        probe_timeout=5,
    )
    fingerprint = repo.get_connection_fingerprint("ollama")
    assert fingerprint is not None
    assert fingerprint.active_credential_id is None
    defaults = repo.apply_catalog_refresh(
        provider_id="ollama",
        snapshot=(_ollama_desc("llama3.2"),),
        verified_at="2026-01-02T00:00:00+00:00",
        expected=fingerprint,
        policy=OLLAMA_CATALOG_POLICY,
    )
    assert defaults.chat_model is None
    models = repo.list_models("ollama")
    assert len(models) == 1
    assert models[0].enabled is True


def test_sql_apply_uses_policy_knobs_not_provider_id_branching(
    tmp_path: Path,
) -> None:
    """OpenRouter provider with Ollama knobs must follow the knobs."""
    repo = _repo(tmp_path / "c.sqlite")
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60,
        api_key="sk-test",
        actor_user_id="u1",
    )
    custom = CatalogReconcilePolicy(
        new_models_enabled=True, missing_models="hard_delete"
    )
    _apply(
        repo,
        provider_id="openrouter",
        snapshot=(_desc("a/model", ModelCapability.CHAT), _desc("b/model", ModelCapability.CHAT)),
        verified_at="2026-01-02T00:00:00+00:00",
        policy=custom,
    )
    assert all(m.enabled for m in repo.list_models("openrouter"))
    _apply(
        repo,
        provider_id="openrouter",
        snapshot=(_desc("a/model", ModelCapability.CHAT),),
        verified_at="2026-01-03T00:00:00+00:00",
        policy=custom,
    )
    assert {m.model_id for m in repo.list_models("openrouter")} == {"a/model"}
