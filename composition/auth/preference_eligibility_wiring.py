"""Wire preference eligibility to the System AI providers registry (#36)."""

from __future__ import annotations

from domain.providers.system_ai_providers import ProviderCardView, ProviderModelView
from infrastructure.config import Settings


class _EmptyPreferenceProvidersRepository:
    """No System AI registry configured — prefs fall back to env catalog."""

    def list_provider_cards(self) -> tuple[ProviderCardView, ...]:
        return ()

    def list_eligible_default_models(
        self, provider_id: str, *, purpose: str
    ) -> tuple[ProviderModelView, ...]:
        return ()


def build_preference_providers_repository(settings: Settings):
    """Return a read-only registry view, or empty when catalog SQL is unset."""
    if settings.document_catalog.sql_path is None:
        return _EmptyPreferenceProvidersRepository()
    from composition.providers.system_ai_providers_wiring import (
        build_system_ai_providers_repository_readonly,
    )

    return build_system_ai_providers_repository_readonly(settings)
