"""Work-item configuration discovery failures (#410).

Each failure category is a distinct type so a failed discovery is never
downgraded to an empty or unsupported result. Messages are fixed and carry no
provider text, credentials, or identifiers.
"""

from __future__ import annotations

from application.errors import InputRejectedError


class WorkItemConfigurationError(RuntimeError):
    """Base for discovery failures; ``category`` is the stable taxonomy label."""

    category = "failed"
    message = "Work item configuration discovery failed."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.message)


class UnsupportedCapabilityError(WorkItemConfigurationError):
    """The provider cannot describe this configuration for the target."""

    category = "unsupported_capability"
    message = "The work item provider does not support this configuration discovery."


class MissingConfigurationError(WorkItemConfigurationError):
    """The workspace has no usable provider connection or selection."""

    category = "missing_configuration"
    message = "The work item provider is not configured for this workspace."


class PermissionDeniedError(WorkItemConfigurationError):
    """The caller, project, or provider credentials are not authorized."""

    category = "permission_denied"
    message = "Not authorized to discover this work item configuration."


class RateLimitedError(WorkItemConfigurationError):
    """The provider throttled the request."""

    category = "rate_limited"
    message = "The work item provider rate limit was exceeded."

    def __init__(
        self, message: str | None = None, *, retry_after_seconds: int | None = None
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class ConnectionFailedError(WorkItemConfigurationError):
    """The provider could not be reached (network failure or timeout)."""

    category = "connection_failed"
    message = "The work item provider could not be reached."


class TemporarilyUnavailableError(WorkItemConfigurationError):
    """The provider answered with incomplete, malformed, or 5xx metadata."""

    category = "temporarily_unavailable"
    message = "The work item provider metadata is temporarily unavailable."


class WorkItemNotFoundError(WorkItemConfigurationError):
    """The project, work item, or work item type does not exist for the caller."""

    category = "not_found"
    message = "The requested project or work item was not found."


class WorkItemConfigurationInputError(InputRejectedError):
    """Context-specific discovery input was rejected before any provider call."""
