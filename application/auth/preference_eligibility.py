"""Personal preference eligibility against System AI allowlists (#36).

When any System AI provider configuration exists, the registry is authoritative:
only ``list_eligible_default_models(..., purpose="chat")`` pairs are allowed
(including Ollama). Env/runtime catalog is used only when the registry has no
provider rows. Registry read failures raise
``PreferenceEligibilityUnavailableError`` (HTTP 503) instead of falling through
to env models.
"""

from __future__ import annotations

from typing import Protocol

from application.auth.preferences import PreferenceView, catalog_allows_pair
from application.errors import ApplicationValidationError
from application.runtime_settings import RuntimeSettingsCatalog
from domain.providers.system_ai_providers import ProviderCardView, ProviderModelView


class PreferenceEligibilityUnavailableError(RuntimeError):
    """Registry is authoritative but eligibility data could not be loaded."""


class _PreferenceProvidersRepository(Protocol):
    def list_provider_cards(self) -> tuple[ProviderCardView, ...]: ...

    def list_eligible_default_models(
        self, provider_id: str, *, purpose: str
    ) -> tuple[ProviderModelView, ...]: ...


def _registry_authoritative(
    repository: _PreferenceProvidersRepository,
) -> bool:
    return bool(repository.list_provider_cards())


def ensure_preference_eligibility_available(
    repository: _PreferenceProvidersRepository,
) -> None:
    """Raise when registry eligibility data cannot be read."""
    try:
        repository.list_provider_cards()
    except PreferenceEligibilityUnavailableError:
        raise
    except Exception as error:
        raise PreferenceEligibilityUnavailableError(
            "preference eligibility data is temporarily unavailable"
        ) from error


def evaluate_preference_pair(
    repository: _PreferenceProvidersRepository,
    catalog: RuntimeSettingsCatalog,
    provider: str,
    model: str,
) -> bool:
    """Return whether *provider*/*model* may be used as a personal preference."""
    # Exact catalog provider IDs only — reject casing/whitespace variants that
    # SQL ``_require_provider_id`` would otherwise normalize (#36 review).
    if provider not in catalog.providers:
        return False
    if not model.strip():
        return False
    try:
        if not _registry_authoritative(repository):
            return catalog_allows_pair(catalog, provider, model)
        eligible = repository.list_eligible_default_models(
            provider, purpose="chat"
        )
    except PreferenceEligibilityUnavailableError:
        raise
    except Exception as error:
        raise PreferenceEligibilityUnavailableError(
            "preference eligibility data is temporarily unavailable"
        ) from error
    return any(item.model_id == model for item in eligible)


def project_preference_pair(
    repository: _PreferenceProvidersRepository,
    catalog: RuntimeSettingsCatalog,
    *,
    provider: str | None,
    model: str | None,
) -> PreferenceView:
    """Project stored prefs; missing or ineligible pairs are not usable."""
    ensure_preference_eligibility_available(repository)
    if provider is None or model is None:
        return PreferenceView(provider=provider, model=model, usable=False)
    usable = evaluate_preference_pair(repository, catalog, provider, model)
    return PreferenceView(provider=provider, model=model, usable=usable)


def require_preference_pair(
    repository: _PreferenceProvidersRepository,
    catalog: RuntimeSettingsCatalog,
    provider: str,
    model: str,
) -> None:
    """Raise when the pair is not eligible for personal preferences."""
    if not evaluate_preference_pair(repository, catalog, provider, model):
        raise ApplicationValidationError(
            "provider/model pair is not available in the runtime catalog"
        )
