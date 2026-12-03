"""RefreshProviderModelCatalog application operation (#533)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Sequence

import pytest

from application.providers.refresh_provider_model_catalog import (
    RefreshProviderModelCatalog,
    UnknownCatalogAdapterError,
)
from composition.providers.catalog_registry import CatalogAdapterRegistry
from domain.providers.catalog_errors import CatalogEndpointError, CatalogSnapshotError
from domain.providers.catalog_policy import (
    OLLAMA_CATALOG_POLICY,
    OPENROUTER_CATALOG_POLICY,
)
from domain.providers.model_capabilities import (
    ModelCapability,
    ProviderModelDescriptor,
)
from domain.providers.system_ai_providers import (
    ConnectionRefreshFingerprint,
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
)


@dataclass
class _FakeRepo:
    card: ProviderCardView
    models: dict[str, ProviderModelView] = field(default_factory=dict)
    fingerprint: ConnectionRefreshFingerprint | None = None
    defaults: SystemAiDefaults = field(
        default_factory=lambda: SystemAiDefaults(
            chat_provider=None,
            chat_model=None,
            embedding_provider=None,
            embedding_model=None,
        )
    )
    applied: list[tuple[str, tuple[ProviderModelDescriptor, ...]]] = field(
        default_factory=list
    )
    health_marks: list[tuple[str, str]] = field(default_factory=list)

    def get_provider_card(self, provider: str) -> ProviderCardView | None:
        return self.card if self.card.provider == provider else None

    def get_defaults(self) -> SystemAiDefaults:
        return self.defaults

    def get_connection_fingerprint(
        self, provider_id: str
    ) -> ConnectionRefreshFingerprint | None:
        return self.fingerprint

    def apply_catalog_refresh(
        self,
        *,
        provider_id: str,
        snapshot: Sequence[ProviderModelDescriptor],
        verified_at: str,
        expected: ConnectionRefreshFingerprint,
        policy,
    ) -> SystemAiDefaults:
        assert expected == self.fingerprint
        self.applied.append((provider_id, tuple(snapshot), policy))
        self.card = replace(
            self.card,
            catalog_refresh_health="ok",
            catalog_refresh_attempted_at=verified_at,
            catalog_refresh_succeeded_at=verified_at,
        )
        return self.defaults

    def mark_catalog_refresh_health(
        self, provider_id: str, *, health: str, attempted_at: str
    ) -> ProviderCardView:
        self.health_marks.append((provider_id, health))
        self.card = replace(
            self.card,
            catalog_refresh_health=health,  # type: ignore[arg-type]
            catalog_refresh_attempted_at=attempted_at,
        )
        return self.card


class _OkCatalog:
    def fetch_snapshot(self, *, provider_id, base_url, api_key):
        assert api_key == "test-api-key"
        return (
            ProviderModelDescriptor(
                provider_id=provider_id,
                model_id="openai/gpt-4o",
                display_name="GPT-4o",
                capabilities=frozenset({ModelCapability.CHAT}),
                capability_status="verified",
                source="openrouter:models",
            ),
        )


class _FailingCatalog:
    def fetch_snapshot(self, *, provider_id, base_url, api_key):
        raise CatalogEndpointError("down")


def _card() -> ProviderCardView:
    return ProviderCardView(
        provider="openrouter",
        display_name="OpenRouter",
        status="active",
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60.0,
        probe_timeout=None,
        credential_key_hint="cret",
        credential_status="active",
        available_model_count=0,
        allowed_model_count=0,
        supports_embeddings=True,
        active_credential_id="cred_1",
    )


def test_refresh_fetches_via_registry_and_applies_snapshot() -> None:
    repo = _FakeRepo(
        card=_card(),
        fingerprint=ConnectionRefreshFingerprint(
            provider_id="openrouter",
            status="active",
            base_url="https://openrouter.ai/api/v1",
            active_credential_id="cred_1",
        ),
    )
    use_case = RefreshProviderModelCatalog(
        repository=repo,
        registry=CatalogAdapterRegistry({"openrouter": _OkCatalog()}),
        resolve_api_key=lambda _p: "test-api-key",
        clock=lambda: datetime(2026, 2, 1, tzinfo=timezone.utc),
    )
    result = use_case.execute("openrouter")
    assert result.model_count == 1
    assert repo.applied
    assert repo.applied[0][0] == "openrouter"
    assert result.card.catalog_refresh_health == "ok"


def test_temporary_failure_marks_health_without_apply() -> None:
    repo = _FakeRepo(
        card=_card(),
        fingerprint=ConnectionRefreshFingerprint(
            provider_id="openrouter",
            status="active",
            base_url="https://openrouter.ai/api/v1",
            active_credential_id="cred_1",
        ),
    )
    use_case = RefreshProviderModelCatalog(
        repository=repo,
        registry=CatalogAdapterRegistry({"openrouter": _FailingCatalog()}),
        resolve_api_key=lambda _p: "test-api-key",
    )
    result = use_case.execute("openrouter")
    assert repo.applied == []
    assert repo.health_marks == [("openrouter", "unavailable")]
    assert result.card.catalog_refresh_health == "unavailable"


def test_unknown_adapter_fails_closed_without_openrouter_branch() -> None:
    repo = _FakeRepo(
        card=_card(),
        fingerprint=ConnectionRefreshFingerprint(
            provider_id="openrouter",
            status="active",
            base_url="https://openrouter.ai/api/v1",
            active_credential_id="cred_1",
        ),
    )
    use_case = RefreshProviderModelCatalog(
        repository=repo,
        registry=CatalogAdapterRegistry({}),
        resolve_api_key=lambda _p: None,
    )
    with pytest.raises(UnknownCatalogAdapterError):
        use_case.execute("openrouter")


def test_refresh_passes_openrouter_reconcile_policy() -> None:
    repo = _FakeRepo(
        card=_card(),
        fingerprint=ConnectionRefreshFingerprint(
            provider_id="openrouter",
            status="active",
            base_url="https://openrouter.ai/api/v1",
            active_credential_id="cred_1",
        ),
    )
    use_case = RefreshProviderModelCatalog(
        repository=repo,
        registry=CatalogAdapterRegistry({"openrouter": _OkCatalog()}),
        resolve_api_key=lambda _p: "test-api-key",
    )
    use_case.execute("openrouter")
    assert repo.applied[0][2] == OPENROUTER_CATALOG_POLICY


def test_refresh_passes_ollama_reconcile_policy() -> None:
    card = ProviderCardView(
        provider="ollama",
        display_name="Ollama",
        status="active",
        base_url="http://127.0.0.1:11434",
        request_timeout=60.0,
        probe_timeout=None,
        credential_key_hint=None,
        credential_status="missing",
        available_model_count=0,
        allowed_model_count=0,
        supports_embeddings=False,
        active_credential_id=None,
    )

    class _OllamaCatalog:
        def fetch_snapshot(self, *, provider_id, base_url, api_key):
            assert api_key is None
            return (
                ProviderModelDescriptor(
                    provider_id=provider_id,
                    model_id="llama3.2",
                    display_name="llama3.2",
                    capabilities=frozenset({ModelCapability.CHAT}),
                    capability_status="verified",
                    source="ollama:show",
                ),
            )

    repo = _FakeRepo(
        card=card,
        fingerprint=ConnectionRefreshFingerprint(
            provider_id="ollama",
            status="active",
            base_url="http://127.0.0.1:11434",
            active_credential_id=None,
        ),
    )
    use_case = RefreshProviderModelCatalog(
        repository=repo,
        registry=CatalogAdapterRegistry({"ollama": _OllamaCatalog()}),
        resolve_api_key=lambda _p: None,
    )
    use_case.execute("ollama")
    assert repo.applied[0][2] == OLLAMA_CATALOG_POLICY


def test_catalog_snapshot_error_marks_unavailable_without_apply() -> None:
    class _EmptyCatalog:
        def fetch_snapshot(self, *, provider_id, base_url, api_key):
            raise CatalogSnapshotError("empty")

    repo = _FakeRepo(
        card=_card(),
        fingerprint=ConnectionRefreshFingerprint(
            provider_id="openrouter",
            status="active",
            base_url="https://openrouter.ai/api/v1",
            active_credential_id="cred_1",
        ),
    )
    use_case = RefreshProviderModelCatalog(
        repository=repo,
        registry=CatalogAdapterRegistry({"openrouter": _EmptyCatalog()}),
        resolve_api_key=lambda _p: "test-api-key",
    )
    result = use_case.execute("openrouter")
    assert repo.applied == []
    assert repo.health_marks == [("openrouter", "unavailable")]
    assert result.card.catalog_refresh_health == "unavailable"


def test_unexpected_adapter_failure_marks_stale_without_apply() -> None:
    class _BoomCatalog:
        def fetch_snapshot(self, *, provider_id, base_url, api_key):
            raise RuntimeError("boom")

    repo = _FakeRepo(
        card=_card(),
        fingerprint=ConnectionRefreshFingerprint(
            provider_id="openrouter",
            status="active",
            base_url="https://openrouter.ai/api/v1",
            active_credential_id="cred_1",
        ),
    )
    use_case = RefreshProviderModelCatalog(
        repository=repo,
        registry=CatalogAdapterRegistry({"openrouter": _BoomCatalog()}),
        resolve_api_key=lambda _p: "test-api-key",
    )
    result = use_case.execute("openrouter")
    assert repo.applied == []
    assert repo.health_marks == [("openrouter", "stale")]
    assert result.card.catalog_refresh_health == "stale"
