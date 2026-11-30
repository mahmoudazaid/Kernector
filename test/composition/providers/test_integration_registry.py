"""ProviderSettingsIntegrationRegistry (#465)."""

from __future__ import annotations

from composition.providers.integration_registry import (
    ProviderSettingsIntegrationRegistry,
    UnavailableCredentialProbe,
)
from domain.providers.probe import ProbeOutcome


class _ConfiguredProbe:
    def probe(self, provider: str, plaintext_secret: str) -> ProbeOutcome:
        _ = provider, plaintext_secret
        return ProbeOutcome.CONFIGURED


def test_unregistered_provider_falls_back_to_unavailable() -> None:
    registry = ProviderSettingsIntegrationRegistry()
    probe = registry.probe_for("openai")
    assert isinstance(probe, UnavailableCredentialProbe)
    assert probe.probe("openai", "secret") is ProbeOutcome.UNAVAILABLE
    assert registry.is_available("openai") is False


def test_register_probe_does_not_replace_other_providers() -> None:
    registry = ProviderSettingsIntegrationRegistry()
    registry.register("openai", available=True, probe=_ConfiguredProbe())
    assert registry.is_available("openai") is True
    assert registry.probe_for("openai").probe("openai", "x") is ProbeOutcome.CONFIGURED
    assert registry.is_available("anthropic") is False
    assert (
        registry.probe_for("anthropic").probe("anthropic", "x")
        is ProbeOutcome.UNAVAILABLE
    )


def test_unavailable_probe_ignores_secret() -> None:
    probe = UnavailableCredentialProbe()
    assert probe.probe("ollama", "anything") is ProbeOutcome.UNAVAILABLE
