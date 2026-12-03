"""DetectAndCreate / DetectAndUpdate AI connection use cases."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import pytest

from application.providers.detect_ai_connection import (
    DetectAndCreateAiConnection,
    DetectAndCreateAiConnectionRequest,
    DetectAndUpdateAiConnection,
    DetectAndUpdateAiConnectionRequest,
    RediscoverProviderModels,
    UnsupportedAiServiceError,
)
from application.providers.refresh_provider_model_catalog import (
    RefreshProviderModelCatalogResult,
)
from domain.providers.errors import ProfileCredentialError
from domain.providers.system_ai_providers import (
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
    display_name_for,
)


@dataclass
class _FakeRepo:
    cards: dict[str, ProviderCardView] = field(default_factory=dict)
    models: dict[str, list[ProviderModelView]] = field(default_factory=dict)
    upsert_calls: list[tuple[str, dict]] = field(default_factory=list)
    persisted_keys: list[str] = field(default_factory=list)

    def list_provider_cards(self) -> tuple[ProviderCardView, ...]:
        return tuple(self.cards.values())

    def get_provider_card(self, provider: str) -> ProviderCardView | None:
        return self.cards.get(provider)

    def upsert_openrouter(self, **kwargs):  # noqa: ANN003
        key = kwargs.get("api_key")
        if key:
            self.persisted_keys.append(key)
        elif "openrouter" not in self.cards:
            raise ProfileCredentialError(
                "openrouter_api_key is required to configure OpenRouter"
            )
        self.upsert_calls.append(("openrouter", dict(kwargs)))
        card = ProviderCardView(
            provider="openrouter",
            display_name=kwargs.get("display_name") or display_name_for("openrouter"),
            status="configured",
            base_url=kwargs.get("base_url"),
            request_timeout=kwargs.get("request_timeout") or 60.0,
            probe_timeout=None,
            credential_key_hint="cret" if key or "openrouter" in self.cards else None,
            credential_status="active",
            available_model_count=len(self.models.get("openrouter", [])),
            allowed_model_count=len(self.models.get("openrouter", [])),
            supports_embeddings=True,
        )
        self.cards["openrouter"] = card
        return card

    def upsert_ollama(self, **kwargs):  # noqa: ANN003
        self.upsert_calls.append(("ollama", dict(kwargs)))
        card = ProviderCardView(
            provider="ollama",
            display_name=kwargs.get("display_name") or display_name_for("ollama"),
            status="configured",
            base_url=kwargs.get("base_url"),
            request_timeout=kwargs.get("request_timeout") or 60.0,
            probe_timeout=kwargs.get("probe_timeout"),
            credential_key_hint=None,
            credential_status=None,
            available_model_count=len(self.models.get("ollama", [])),
            allowed_model_count=len(self.models.get("ollama", [])),
            supports_embeddings=False,
        )
        self.cards["ollama"] = card
        return card

    def reveal_active_secret(self, provider: str) -> str | None:
        if provider == "openrouter" and self.persisted_keys:
            return self.persisted_keys[-1]
        return None


@dataclass
class _FakeDetector:
    result: str | None
    seen: list[dict] = field(default_factory=list)

    def detect(self, *, base_url: str, api_key: str | None) -> str | None:
        self.seen.append({"base_url": base_url, "api_key": api_key})
        return self.result


@dataclass
class _FakeCatalogRefresh:
    repo: _FakeRepo
    fail: bool = False
    model_count: int = 2
    calls: list[str] = field(default_factory=list)

    def execute(self, provider_id: str) -> RefreshProviderModelCatalogResult:
        self.calls.append(provider_id)
        card = self.repo.cards[provider_id]
        if self.fail:
            card = replace(
                card,
                catalog_refresh_health="unavailable",
                catalog_refresh_attempted_at="2026-03-01T00:00:00+00:00",
            )
            self.repo.cards[provider_id] = card
            return RefreshProviderModelCatalogResult(
                card=card,
                defaults=SystemAiDefaults(
                    chat_provider=None,
                    chat_model=None,
                    embedding_provider=None,
                    embedding_model=None,
                ),
                model_count=0,
            )
        if self.model_count and provider_id not in self.repo.models:
            self.repo.models[provider_id] = [
                ProviderModelView(
                    provider=provider_id,  # type: ignore[arg-type]
                    model_id=f"model-{i}",
                    display_name=f"model-{i}",
                    via_label=f"via {display_name_for(provider_id)}",
                    supports_chat=True,
                    supports_embedding=False,
                    capability_status="verified",
                    enabled=True,
                    updated_at="2020-01-01T00:00:00+00:00",
                )
                for i in range(self.model_count)
            ]
        card = replace(
            card,
            catalog_refresh_health="ok",
            catalog_refresh_attempted_at="2026-03-01T00:00:00+00:00",
            catalog_refresh_succeeded_at="2026-03-01T00:00:00+00:00",
            status="active",
            available_model_count=len(self.repo.models.get(provider_id, [])),
            allowed_model_count=len(self.repo.models.get(provider_id, [])),
        )
        self.repo.cards[provider_id] = card
        return RefreshProviderModelCatalogResult(
            card=card,
            defaults=SystemAiDefaults(
                chat_provider=None,
                chat_model=None,
                embedding_provider=None,
                embedding_model=None,
            ),
            model_count=self.model_count,
        )


def test_detect_create_openrouter_persists_then_refreshes_catalog_once() -> None:
    repo = _FakeRepo()
    detector = _FakeDetector(result="openrouter")
    refresh = _FakeCatalogRefresh(repo=repo)
    secret = "test-openrouter-key"
    result = DetectAndCreateAiConnection(
        repository=repo,
        detector=detector,
        catalog_refresh=refresh,
    ).execute(
        DetectAndCreateAiConnectionRequest(
            base_url="https://openrouter.ai/api/v1",
            api_key=secret,
            actor_user_id="usr_admin",
        )
    )
    assert result.card.provider == "openrouter"
    assert result.card.catalog_refresh_health == "ok"
    assert result.card.catalog_refresh_succeeded_at is not None
    assert secret not in repr(result)
    assert secret not in str(result.card)
    assert detector.seen[0]["api_key"] == secret
    assert refresh.calls == ["openrouter"]
    assert repo.persisted_keys == [secret]
    assert len(repo.upsert_calls) == 1


def test_detect_create_openrouter_refresh_failure_keeps_connection() -> None:
    repo = _FakeRepo()
    refresh = _FakeCatalogRefresh(repo=repo, fail=True)
    result = DetectAndCreateAiConnection(
        repository=repo,
        detector=_FakeDetector(result="openrouter"),
        catalog_refresh=refresh,
    ).execute(
        DetectAndCreateAiConnectionRequest(
            base_url="https://openrouter.ai/api/v1",
            api_key="test-openrouter-key",
            actor_user_id="usr_admin",
        )
    )
    assert "openrouter" in repo.cards
    assert result.card.catalog_refresh_health == "unavailable"
    assert refresh.calls == ["openrouter"]


def test_detect_update_openrouter_refreshes_catalog_once() -> None:
    repo = _FakeRepo()
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60.0,
        api_key="test-existing-key",
        actor_user_id="usr_admin",
    )
    refresh = _FakeCatalogRefresh(repo=repo)
    result = DetectAndUpdateAiConnection(
        repository=repo,
        detector=_FakeDetector(result="openrouter"),
        resolve_api_key=lambda _provider: "test-existing-key",
        catalog_refresh=refresh,
    ).execute(
        DetectAndUpdateAiConnectionRequest(
            provider="openrouter",
            base_url="https://openrouter.ai/api/v1",
            api_key=None,
            actor_user_id="usr_admin",
        )
    )
    assert result.card.catalog_refresh_health == "ok"
    assert refresh.calls == ["openrouter"]


def test_detect_create_ollama_without_api_key() -> None:
    repo = _FakeRepo()
    refresh = _FakeCatalogRefresh(repo=repo, model_count=1)
    result = DetectAndCreateAiConnection(
        repository=repo,
        detector=_FakeDetector(result="ollama"),
        catalog_refresh=refresh,
    ).execute(
        DetectAndCreateAiConnectionRequest(
            base_url="http://localhost:11434",
            api_key=None,
            actor_user_id="usr_admin",
        )
    )
    assert result.card.provider == "ollama"
    assert result.card.allowed_model_count == 1
    assert result.card.catalog_refresh_health == "ok"
    assert refresh.calls == ["ollama"]
    assert repo.upsert_calls[0][0] == "ollama"


def test_openrouter_requires_key_after_detection_and_does_not_persist() -> None:
    repo = _FakeRepo()
    with pytest.raises(ProfileCredentialError):
        DetectAndCreateAiConnection(
            repository=repo,
            detector=_FakeDetector(result="openrouter"),
            catalog_refresh=_FakeCatalogRefresh(repo=repo),
        ).execute(
            DetectAndCreateAiConnectionRequest(
                base_url="https://openrouter.ai/api/v1",
                api_key=None,
                actor_user_id="usr_admin",
            )
        )
    assert repo.cards == {}
    assert repo.upsert_calls == []


def test_unsupported_or_ambiguous_service_fails_safely() -> None:
    repo = _FakeRepo()
    with pytest.raises(UnsupportedAiServiceError, match="Unsupported AI service"):
        DetectAndCreateAiConnection(
            repository=repo,
            detector=_FakeDetector(result=None),
            catalog_refresh=_FakeCatalogRefresh(repo=repo),
        ).execute(
            DetectAndCreateAiConnectionRequest(
                base_url="https://example.com/v1",
                api_key="test-key-looks-openrouter",
                actor_user_id="usr_admin",
            )
        )
    assert repo.cards == {}


def test_detection_ignores_api_key_prefix() -> None:
    """Detector must not receive a classification hint from key shape."""
    repo = _FakeRepo()
    detector = _FakeDetector(result="ollama")
    DetectAndCreateAiConnection(
        repository=repo,
        detector=detector,
        catalog_refresh=_FakeCatalogRefresh(repo=repo, model_count=0),
    ).execute(
        DetectAndCreateAiConnectionRequest(
            base_url="http://127.0.0.1:11434",
            api_key="test-key-unused-for-detection",
            actor_user_id="usr_admin",
        )
    )
    assert detector.seen[0]["api_key"] == "test-key-unused-for-detection"
    assert repo.upsert_calls[0][0] == "ollama"


def test_discovery_failure_keeps_valid_connection() -> None:
    repo = _FakeRepo()
    refresh = _FakeCatalogRefresh(repo=repo, fail=True)
    result = DetectAndCreateAiConnection(
        repository=repo,
        detector=_FakeDetector(result="ollama"),
        catalog_refresh=refresh,
    ).execute(
        DetectAndCreateAiConnectionRequest(
            base_url="http://localhost:11434",
            api_key=None,
            actor_user_id="usr_admin",
        )
    )
    assert "ollama" in repo.cards
    assert result.card.catalog_refresh_health == "unavailable"
    assert result.card.allowed_model_count == 0


def test_update_must_match_expected_provider() -> None:
    repo = _FakeRepo()
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60.0,
        api_key="test-existing-key",
        actor_user_id="usr_admin",
    )
    with pytest.raises(UnsupportedAiServiceError):
        DetectAndUpdateAiConnection(
            repository=repo,
            detector=_FakeDetector(result="ollama"),
            resolve_api_key=lambda _provider: "test-existing-key",
            catalog_refresh=_FakeCatalogRefresh(repo=repo),
        ).execute(
            DetectAndUpdateAiConnectionRequest(
                provider="openrouter",
                base_url="http://localhost:11434",
                api_key=None,
                actor_user_id="usr_admin",
            )
        )


def test_rediscover_is_thin_alias_of_catalog_refresh() -> None:
    repo = _FakeRepo()
    repo.upsert_ollama(
        base_url="http://localhost:11434",
        request_timeout=60.0,
        probe_timeout=5.0,
    )
    refresh = _FakeCatalogRefresh(repo=repo, model_count=1)
    result = RediscoverProviderModels(catalog_refresh=refresh).execute("ollama")
    assert refresh.calls == ["ollama"]
    assert result.card.catalog_refresh_health == "ok"
    assert result.card.allowed_model_count == 1


def test_rediscover_openrouter_uses_same_catalog_refresh() -> None:
    repo = _FakeRepo()
    repo.upsert_openrouter(
        base_url="https://openrouter.ai/api/v1",
        request_timeout=60.0,
        api_key="test-key",
        actor_user_id="usr_admin",
    )
    refresh = _FakeCatalogRefresh(repo=repo)
    result = RediscoverProviderModels(catalog_refresh=refresh).execute("openrouter")
    assert refresh.calls == ["openrouter"]
    assert result.card.catalog_refresh_health == "ok"
