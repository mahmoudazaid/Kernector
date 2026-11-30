"""Composition wiring for workspace AI providers (#465)."""

from composition.providers.integration_registry import (
    ProviderSettingsIntegration,
    ProviderSettingsIntegrationRegistry,
    UnavailableCredentialProbe,
    build_provider_settings_integration_registry,
    reset_provider_settings_integration_registry_for_tests,
)
from composition.providers.stores import (
    WorkspaceAiSettingsBundle,
    build_workspace_ai_settings,
    clear_workspace_ai_settings_cache,
)

__all__ = [
    "ProviderSettingsIntegration",
    "ProviderSettingsIntegrationRegistry",
    "UnavailableCredentialProbe",
    "WorkspaceAiSettingsBundle",
    "build_provider_settings_integration_registry",
    "build_workspace_ai_settings",
    "clear_workspace_ai_settings_cache",
    "reset_provider_settings_integration_registry_for_tests",
]
