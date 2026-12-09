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


class WorkItemCreateError(RuntimeError):
    """Base for create-path failures; separate from discovery taxonomy (#648)."""

    category = "failed"
    message = "Work item create failed."

    def __init__(
        self,
        message: str | None = None,
        *,
        issues: tuple[object, ...] | None = None,
    ) -> None:
        super().__init__(message or self.message)
        self.issues = issues or ()


class CreateValidationFailedError(WorkItemCreateError):
    """Create payload failed validation against metadata."""

    category = "validation_failed"
    message = "Work item create payload failed validation."


class ClientMetadataRejectedError(WorkItemCreateError):
    """Client-supplied create metadata was malformed, oversized, or unsafe."""

    category = "client_metadata_rejected"
    message = "Client-supplied create metadata was rejected."


class UnsupportedWorkItemTypeError(WorkItemCreateError):
    """The work item type is not in the metadata types section."""

    category = "unsupported_work_item_type"
    message = "The work item type is not supported for create."


class MetadataInsufficientError(WorkItemCreateError):
    """Metadata cannot support the requested create validation."""

    category = "metadata_insufficient"
    message = "Create metadata is insufficient for validation."


class ApprovalRequiredError(WorkItemCreateError):
    """A create write requires approval before execution."""

    category = "approval_required"
    message = "Work item create requires approval."


class ApprovalInvalidatedError(WorkItemCreateError):
    """A prior create approval no longer matches the payload or metadata."""

    category = "approval_invalidated"
    message = "Work item create approval is no longer valid."


class AmbiguousWriteError(WorkItemCreateError):
    """Create write outcome is ambiguous; surfaces must not advise retry."""

    category = "ambiguous_write"
    message = "Work item create result is ambiguous."


class DuplicateSuspectedError(WorkItemCreateError):
    """Create may have duplicated an existing work item."""

    category = "duplicate_suspected"
    message = "Work item create may have created a duplicate."
