"""Errors for workspace AI credential vault and profile operations (#461/#463)."""

from __future__ import annotations


class CredentialVaultError(Exception):
    """Base for credential vault failures (sanitized messages only)."""


class CredentialConflictError(CredentialVaultError):
    """An active credential already exists for the provider, or a write conflicted."""


class CredentialNotFoundError(CredentialVaultError):
    """No matching credential for the requested lookup or active mutation."""


class CredentialInactiveError(CredentialVaultError):
    """The credential exists but is not active for the requested operation."""


class ProfileError(Exception):
    """Base for workspace AI profile failures (sanitized messages only)."""


class ProfileNotFoundError(ProfileError):
    """No matching profile for the requested purpose or id."""


class ProfileActivationError(ProfileError):
    """Profile could not be activated (capability or validation failure)."""


class ProfileValidationError(ProfileError):
    """Profile field validation failed (sanitized message only)."""


class ProfileCredentialError(ProfileError):
    """Referenced credential is missing, inactive, or mismatched."""


class ProfileConflictError(ProfileError):
    """Mutation blocked because the resource is in use (typed 409)."""


class JudgePurposeUnavailableError(ProfileError):
    """Judge purpose cannot be resolved from System AI Settings (#576)."""


class PromoteDeploymentAiError(RuntimeError):
    """Promotion failed with a sanitized, actionable message (no secrets)."""
