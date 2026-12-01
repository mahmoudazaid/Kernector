"""Workspace AI provider capability registry and credential vault models."""

from domain.providers.capabilities import (
    ProviderCapabilities,
    ProviderId,
    Purpose,
    capabilities_for,
    known_providers,
    supports,
)
from domain.providers.credentials import (
    CredentialStatus,
    WorkspaceCredential,
    key_hint_for_secret,
    new_credential_id,
)
from domain.providers.gating import require_provider_purpose
from domain.providers.ports import CredentialSecretReveal, CredentialStore, ProfileStore
from domain.providers.profiles import (
    ProfileStatus,
    ResolvedAiProfile,
    WorkspaceAiProfile,
    canonical_parameters_json,
    is_credentialless_provider,
    new_profile_id,
    validate_base_url,
    validate_credential_id,
    validate_model_id,
    validate_parameters,
    validate_profile_id,
    validate_provider,
    validate_purpose,
)

__all__ = [
    "CredentialSecretReveal",
    "CredentialStatus",
    "CredentialStore",
    "ProfileStatus",
    "ProfileStore",
    "ProviderCapabilities",
    "ProviderId",
    "Purpose",
    "ResolvedAiProfile",
    "WorkspaceAiProfile",
    "WorkspaceCredential",
    "canonical_parameters_json",
    "capabilities_for",
    "is_credentialless_provider",
    "key_hint_for_secret",
    "known_providers",
    "new_credential_id",
    "new_profile_id",
    "require_provider_purpose",
    "supports",
    "validate_base_url",
    "validate_credential_id",
    "validate_model_id",
    "validate_parameters",
    "validate_profile_id",
    "validate_provider",
    "validate_purpose",
]
