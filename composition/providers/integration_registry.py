"""Provider Settings integration registry and fail-closed probe (#465)."""

from __future__ import annotations

from dataclasses import dataclass

from domain.providers.ports import CredentialProbe
from domain.providers.probe import ProbeOutcome

__all__ = [
    "ProviderSettingsIntegration",
    "ProviderSettingsIntegrationRegistry",
    "UnavailableCredentialProbe",
    "build_provider_settings_integration_registry",
]


class UnavailableCredentialProbe:
    """Fail-closed probe used when no provider Story has registered one."""

    def probe(self, provider: str, plaintext_secret: str) -> ProbeOutcome:
        _ = provider, plaintext_secret
        return ProbeOutcome.UNAVAILABLE


@dataclass(frozen=True, slots=True)
class ProviderSettingsIntegration:
    """Settings integration readiness and optional probe for one provider."""

    available: bool
    probe: CredentialProbe | None = None


class ProviderSettingsIntegrationRegistry:
    """Composition-owned dispatcher keyed by provider id.

    Provider Stories (#514–#518) register independently without replacing
    unrelated providers. #465 registers no real integrations.
    """

    def __init__(self) -> None:
        self._entries: dict[str, ProviderSettingsIntegration] = {}
        self._fallback = UnavailableCredentialProbe()

    def register(
        self,
        provider_id: str,
        *,
        available: bool,
        probe: CredentialProbe | None = None,
    ) -> None:
        """Record or replace the integration for *provider_id* only."""
        known = provider_id.strip() if isinstance(provider_id, str) else ""
        if not known:
            raise ValueError("provider_id must be non-blank")
        self._entries[known] = ProviderSettingsIntegration(
            available=available, probe=probe
        )

    def is_available(self, provider_id: str) -> bool:
        entry = self._entries.get(provider_id)
        return bool(entry and entry.available)

    def probe_for(self, provider_id: str) -> CredentialProbe:
        entry = self._entries.get(provider_id)
        if entry is not None and entry.probe is not None:
            return entry.probe
        return self._fallback

    def entries(self) -> dict[str, ProviderSettingsIntegration]:
        """Return a shallow copy of registered integrations."""
        return dict(self._entries)


_REGISTRY = ProviderSettingsIntegrationRegistry()


def build_provider_settings_integration_registry() -> ProviderSettingsIntegrationRegistry:
    """Return the process-level Settings integration registry (#465)."""
    return _REGISTRY


def reset_provider_settings_integration_registry_for_tests() -> None:
    """Drop registered integrations (tests only)."""
    global _REGISTRY
    _REGISTRY = ProviderSettingsIntegrationRegistry()
