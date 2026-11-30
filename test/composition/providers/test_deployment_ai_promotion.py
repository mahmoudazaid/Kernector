"""Settings-driven deployment AI promotion wiring (#520)."""

from __future__ import annotations

from pathlib import Path

import pytest

from composition import load_runtime_settings
from composition.providers.deployment_ai_promotion import (
    legacy_workspaces_from_settings,
    promote_from_settings,
)
from domain.providers.errors import PromoteDeploymentAiError
from domain.providers.profiles import ProfileStatus
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_profiles import SqlProfileStore
from infrastructure.providers.sql_store import SqlCredentialStore


@pytest.fixture(autouse=True)
def _no_vault_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WORKSPACE_CREDENTIAL_MASTER_KEY", raising=False)
    monkeypatch.delenv("WORKSPACE_CREDENTIAL_MASTER_KEY_VERSION", raising=False)


def _seed_legacy(path: Path) -> None:
    crypto = SecretCrypto(master_key=b"\x55" * 32, key_version=1)
    credential = SqlCredentialStore(path, "ws-a", crypto=crypto).insert_active(
        credential_id="cred_1",
        provider="openrouter",
        plaintext_secret="test-wiring-secret-zzzz",
        key_hint="zzzz",
        created_by="usr_admin",
    )
    profiles = SqlProfileStore(path, "ws-a")
    for purpose in ("chat", "embedding"):
        profiles.upsert(
            profile_id=f"prof_{purpose}",
            purpose=purpose,
            provider="openrouter",
            model_id=f"{purpose}-model",
            base_url=None,
            credential_id=credential.credential_id,
            parameters={},
            status=ProfileStatus.ACTIVE,
        )


def test_promotion_without_legacy_rows_needs_no_vault_key() -> None:
    result = promote_from_settings(load_runtime_settings(), from_workspace=None)

    assert result.completed is True
    assert result.configuration_written is False


def test_promotion_with_legacy_rows_requires_vault_key() -> None:
    settings = load_runtime_settings()
    path = settings.document_catalog.sql_path
    assert path is not None
    _seed_legacy(path)

    with pytest.raises(PromoteDeploymentAiError, match="master key is required"):
        promote_from_settings(settings, from_workspace=None)

    assert legacy_workspaces_from_settings(settings) == ("ws-a",)
