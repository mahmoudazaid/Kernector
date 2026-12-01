"""SaveSystemAiSettings / GetSystemAiSettings (#465)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from application.providers.save_system_ai_settings import (
    GetSystemAiSettings,
    SaveSystemAiSettings,
    SaveSystemAiSettingsRequest,
)
from domain.providers.credentials import CredentialStatus, key_hint_for_secret
from domain.providers.errors import ProfileCredentialError, ProfileValidationError
from domain.providers.system_ai import SystemAiSettingsView
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_deployment_store import SqlDeploymentCredentialStore
from infrastructure.providers.sql_system_ai import SqlSystemAiConfigurationStore
from infrastructure.providers.sql_system_ai_settings import SqlSystemAiSettingsRepository


def _crypto() -> SecretCrypto:
    return SecretCrypto(master_key=b"\x44" * 32, key_version=1)


def _repo(path: Path) -> SqlSystemAiSettingsRepository:
    return SqlSystemAiSettingsRepository(path, crypto=_crypto())


def _openrouter_request(
    *,
    openrouter_api_key: str | None = "sk-test-openrouter-secret",
    **overrides: object,
) -> SaveSystemAiSettingsRequest:
    payload = {
        "primary_provider": "openrouter",
        "provider_base_url": "https://openrouter.ai/api/v1",
        "default_chat_model": "openai/gpt-4o-mini",
        "allowed_chat_models": ("openai/gpt-4o-mini", "anthropic/claude-3.5"),
        "embedding_model": "openai/text-embedding-3-small",
        "provider_timeout": 60.0,
        "ollama_base_url": None,
        "ollama_default_model": None,
        "ollama_timeout": None,
        "ollama_probe_timeout": None,
        "openrouter_api_key": openrouter_api_key,
        "actor_user_id": "usr_admin",
    }
    payload.update(overrides)
    return SaveSystemAiSettingsRequest(**payload)  # type: ignore[arg-type]


def test_save_creates_openrouter_credential_and_configuration(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    use_case = SaveSystemAiSettings(repository=_repo(path))
    view = use_case.execute(_openrouter_request())
    assert view.configured is True
    assert view.primary_provider == "openrouter"
    assert view.openrouter_credential_status == "active"
    assert view.openrouter_credential_key_hint == key_hint_for_secret(
        "sk-test-openrouter-secret"
    )
    assert "sk-test-openrouter-secret" not in repr(view)
    assert SqlSystemAiConfigurationStore(path).get() is not None
    assert (
        SqlDeploymentCredentialStore(path, crypto=_crypto()).get_active("openrouter")
        is not None
    )


def test_save_rotates_existing_active_openrouter_credential(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    use_case = SaveSystemAiSettings(repository=_repo(path))
    first = use_case.execute(_openrouter_request())
    second = use_case.execute(
        _openrouter_request(openrouter_api_key="sk-rotated-openrouter-value")
    )
    assert second.openrouter_credential_key_hint == key_hint_for_secret(
        "sk-rotated-openrouter-value"
    )
    store = SqlDeploymentCredentialStore(path, crypto=_crypto())
    active = store.get_active("openrouter")
    assert active is not None
    assert active.rotated_at is not None
    assert first.openrouter_credential_key_hint != second.openrouter_credential_key_hint


def test_ollama_primary_requires_seeded_openrouter_for_embeddings(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    creds = SqlDeploymentCredentialStore(path, crypto=_crypto())
    creds.insert_active(
        credential_id="cred_or",
        provider="openrouter",
        plaintext_secret="sk-seeded-openrouter",
        key_hint=key_hint_for_secret("sk-seeded-openrouter"),
        created_by="usr_admin",
    )
    use_case = SaveSystemAiSettings(repository=_repo(path))
    view = use_case.execute(
        _openrouter_request(
            primary_provider="ollama",
            provider_base_url=None,
            ollama_base_url="http://127.0.0.1:11434",
            ollama_default_model="llama3.2",
            ollama_timeout=30.0,
            ollama_probe_timeout=5.0,
            openrouter_api_key=None,
        )
    )
    assert view.configured is True
    assert view.primary_provider == "ollama"
    assert view.ollama_default_model == "llama3.2"
    assert view.openrouter_credential_status == "active"
    cfg = SqlSystemAiConfigurationStore(path).get()
    assert cfg is not None
    assert cfg.credential_id is None


def test_ollama_without_openrouter_credential_fails(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    use_case = SaveSystemAiSettings(repository=_repo(path))
    with pytest.raises(ProfileCredentialError, match="openrouter"):
        use_case.execute(
            _openrouter_request(
                primary_provider="ollama",
                provider_base_url=None,
                ollama_base_url="http://127.0.0.1:11434",
                ollama_default_model="llama3.2",
                openrouter_api_key=None,
            )
        )
    assert SqlSystemAiConfigurationStore(path).get() is None


def test_rejects_unsupported_primary_providers_before_write(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    use_case = SaveSystemAiSettings(repository=_repo(path))
    for provider in ("openai", "anthropic", "gemini", "unknown"):
        with pytest.raises(ProfileValidationError, match="not supported"):
            use_case.execute(_openrouter_request(primary_provider=provider))
    assert SqlDeploymentCredentialStore(path, crypto=_crypto()).list() == ()


def test_validation_failure_does_not_create_credential(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    use_case = SaveSystemAiSettings(repository=_repo(path))
    with pytest.raises(ProfileValidationError):
        use_case.execute(
            _openrouter_request(
                default_chat_model="missing-from-allowlist",
                allowed_chat_models=("openai/gpt-4o-mini",),
            )
        )
    assert SqlDeploymentCredentialStore(path, crypto=_crypto()).list() == ()
    assert SqlSystemAiConfigurationStore(path).get() is None


def test_config_persistence_failure_rolls_back_credential(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"

    class BoomRepo(SqlSystemAiSettingsRepository):
        def _upsert_configuration(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            raise RuntimeError("config write failed")

    use_case = SaveSystemAiSettings(repository=BoomRepo(path, crypto=_crypto()))
    with pytest.raises(RuntimeError, match="config write failed"):
        use_case.execute(_openrouter_request())
    assert SqlDeploymentCredentialStore(path, crypto=_crypto()).list() == ()
    assert SqlSystemAiConfigurationStore(path).get() is None


def test_concurrent_first_saves_leave_one_active_credential(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"

    def _run(index: int) -> SystemAiSettingsView | Exception:
        try:
            return SaveSystemAiSettings(repository=_repo(path)).execute(
                _openrouter_request(
                    openrouter_api_key=f"sk-concurrent-secret-{index:02d}-value"
                )
            )
        except Exception as error:  # noqa: BLE001 - collect concurrent outcomes
            return error

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_run, range(8)))

    assert any(isinstance(result, SystemAiSettingsView) for result in results)
    store = SqlDeploymentCredentialStore(path, crypto=_crypto())
    active = [
        row for row in store.list() if row.status == CredentialStatus.ACTIVE
    ]
    assert len(active) == 1
    assert SqlSystemAiConfigurationStore(path).get() is not None


def test_get_unconfigured_returns_configured_false(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    view = GetSystemAiSettings(repository=_repo(path)).execute()
    assert view.configured is False
    assert view.primary_provider is None
    assert view.openrouter_credential_status == "missing"
    assert view.openrouter_credential_key_hint is None


def test_save_creates_new_active_when_only_revoked_openrouter_exists(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalog.sqlite"
    creds = SqlDeploymentCredentialStore(path, crypto=_crypto())
    creds.insert_active(
        credential_id="cred_old",
        provider="openrouter",
        plaintext_secret="sk-old-secret-value",
        key_hint=key_hint_for_secret("sk-old-secret-value"),
        created_by="usr_admin",
    )
    creds.revoke_active("openrouter")
    view = SaveSystemAiSettings(repository=_repo(path)).execute(
        _openrouter_request(openrouter_api_key="sk-new-after-revoke-value")
    )
    assert view.configured is True
    assert view.openrouter_credential_status == "active"
    assert view.openrouter_credential_key_hint == key_hint_for_secret(
        "sk-new-after-revoke-value"
    )
    active = [
        row
        for row in SqlDeploymentCredentialStore(path, crypto=_crypto()).list()
        if row.status == CredentialStatus.ACTIVE
    ]
    assert len(active) == 1
    assert active[0].credential_id != "cred_old"


def test_get_shows_terminal_openrouter_metadata_without_configuration(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalog.sqlite"
    creds = SqlDeploymentCredentialStore(path, crypto=_crypto())
    creds.insert_active(
        credential_id="cred_or",
        provider="openrouter",
        plaintext_secret="sk-terminal-secret",
        key_hint=key_hint_for_secret("sk-terminal-secret"),
        created_by="usr_admin",
    )
    creds.revoke_active("openrouter")
    view = GetSystemAiSettings(repository=_repo(path)).execute()
    assert view.configured is False
    assert view.openrouter_credential_status == "revoked"
    assert view.openrouter_credential_key_hint == key_hint_for_secret(
        "sk-terminal-secret"
    )


@dataclass
class RecordingRepo:
    calls: list[str] = field(default_factory=list)
    view: SystemAiSettingsView | None = None

    def get_view(self) -> SystemAiSettingsView:
        self.calls.append("get")
        assert self.view is not None
        return self.view

    def save(self, **kwargs) -> SystemAiSettingsView:  # type: ignore[no-untyped-def]
        self.calls.append("save")
        raise AssertionError("save should not be called after validation failure")
