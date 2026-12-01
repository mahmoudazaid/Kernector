"""SqlSystemAiProvidersRepository adapter contract (#527)."""

from __future__ import annotations

from pathlib import Path

from domain.providers.ports import SystemAiProvidersRepository
from infrastructure.providers.secret_crypto import SecretCrypto
from infrastructure.providers.sql_system_ai_providers import SqlSystemAiProvidersRepository
from test.infrastructure.providers.system_ai_providers_contract import (
    assert_system_ai_providers_contract,
)


def _repo(path: Path) -> SystemAiProvidersRepository:
    return SqlSystemAiProvidersRepository(
        path, crypto=SecretCrypto(master_key=b"\x77" * 32, key_version=1)
    )


def test_sql_system_ai_providers_satisfies_port_contract(tmp_path: Path) -> None:
    assert_system_ai_providers_contract(_repo(tmp_path / "catalog.sqlite"))
