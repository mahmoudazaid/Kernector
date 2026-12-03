"""Shared ProviderModelCatalog adapter conformance suite (#533).

Covers adapter-boundary invariants only. Last-known-good persistence, atomic
apply, defaults attention, and concurrency belong in refresh/repository tests.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

import pytest

from domain.providers.catalog_errors import CatalogSnapshotError
from domain.providers.model_capabilities import (
    ModelCapability,
    ProviderModelDescriptor,
)
from domain.providers.ports import ProviderModelCatalog


class CatalogFixture(Protocol):
    def catalog(self) -> ProviderModelCatalog: ...

    def base_url(self) -> str: ...

    def api_key(self) -> str | None: ...

    def provider_id(self) -> str: ...

    def configure_valid_snapshot(self) -> None: ...

    def configure_malformed_top_level(self) -> None: ...

    def configure_unavailable(self) -> None: ...

    def expected_exact_ids(self) -> frozenset[str]: ...


def assert_provider_model_catalog_conformance(fixture: CatalogFixture) -> None:
    """Run the reusable adapter conformance checks against *fixture*.

    Fixtures may optionally expose ``expect_all_verified() -> bool``. When
    false (Ollama #551), a valid snapshot may include unverified descriptors.
    """
    fixture.configure_valid_snapshot()
    catalog = fixture.catalog()
    snapshot = catalog.fetch_snapshot(
        provider_id=fixture.provider_id(),
        base_url=fixture.base_url(),
        api_key=fixture.api_key(),
    )
    _assert_normalized_descriptors(snapshot, provider_id=fixture.provider_id())
    ids = {item.model_id for item in snapshot}
    assert ids == set(fixture.expected_exact_ids())
    expect_all_verified = getattr(fixture, "expect_all_verified", lambda: True)()
    if expect_all_verified:
        assert all(item.capability_status == "verified" for item in snapshot)
    assert all(item.verified_at is None for item in snapshot)
    assert "sk-" not in repr(catalog)
    assert fixture.api_key() not in repr(catalog)

    fixture.configure_malformed_top_level()
    with pytest.raises(CatalogSnapshotError) as malformed:
        catalog.fetch_snapshot(
            provider_id=fixture.provider_id(),
            base_url=fixture.base_url(),
            api_key=fixture.api_key(),
        )
    _assert_secret_safe(str(malformed.value), fixture.api_key())

    fixture.configure_unavailable()
    with pytest.raises(CatalogSnapshotError) as unavailable:
        catalog.fetch_snapshot(
            provider_id=fixture.provider_id(),
            base_url=fixture.base_url(),
            api_key=fixture.api_key(),
        )
    _assert_secret_safe(str(unavailable.value), fixture.api_key())


def _assert_normalized_descriptors(
    snapshot: Sequence[ProviderModelDescriptor], *, provider_id: str
) -> None:
    assert snapshot
    for item in snapshot:
        assert item.provider_id == provider_id
        assert item.model_id.strip()
        assert item.display_name.strip()
        assert item.source.strip()
        for capability in item.capabilities:
            assert capability in (ModelCapability.CHAT, ModelCapability.EMBEDDING)
        if item.capability_status == "unverified":
            assert item.capabilities == frozenset()


def _assert_secret_safe(message: str, api_key: str | None) -> None:
    if api_key:
        assert api_key not in message
    assert "Authorization" not in message
    assert "Bearer " not in message
