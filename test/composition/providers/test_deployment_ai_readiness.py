"""Deployment AI promotion readiness (#520 seam 1 acceptance)."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.providers.promote_deployment_ai import PromoteDeploymentAiError
from composition.providers.deployment_ai_readiness import (
    require_deployment_ai_promotion_ready,
)
from domain.providers.profiles import ProfileStatus
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_profiles import SqlProfileStore
from infrastructure.providers.sql_store import SqlCredentialStore


def test_readiness_passes_without_legacy(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    require_deployment_ai_promotion_ready(path)


def test_readiness_fails_when_legacy_present_and_incomplete(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    crypto = SecretCrypto(master_key=b"\x77" * 32, key_version=1)
    store = SqlCredentialStore(path, "ws-a", crypto=crypto)
    created = store.insert_active(
        credential_id="cred_1",
        provider="openrouter",
        plaintext_secret="test-readiness-secret-xx",
        key_hint="t-xx",
        created_by="usr_admin",
    )
    SqlProfileStore(path, "ws-a").upsert(
        profile_id="prof_chat",
        purpose="chat",
        provider="openrouter",
        model_id="m",
        base_url=None,
        credential_id=created.credential_id,
        parameters={},
        status=ProfileStatus.ACTIVE,
    )
    with pytest.raises(PromoteDeploymentAiError, match="incomplete"):
        require_deployment_ai_promotion_ready(path)
