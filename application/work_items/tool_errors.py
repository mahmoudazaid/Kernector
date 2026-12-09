"""Map work-item application errors to domain tool failures (#410 + #648).

Composition MCP adapters must delegate here so discovery and create taxonomies
cannot drift.
"""

from __future__ import annotations

from application.work_items.errors import (
    AmbiguousWriteError,
    ApprovalInvalidatedError,
    ApprovalRequiredError,
    ClientMetadataRejectedError,
    ConnectionFailedError,
    CreateValidationFailedError,
    DuplicateSuspectedError,
    MetadataInsufficientError,
    MissingConfigurationError,
    PermissionDeniedError,
    RateLimitedError,
    TemporarilyUnavailableError,
    UnsupportedCapabilityError,
    UnsupportedWorkItemTypeError,
    WorkItemConfigurationError,
    WorkItemCreateError,
    WorkItemNotFoundError,
)
from domain.errors import (
    ToolAmbiguousWriteError,
    ToolApprovalInvalidatedError,
    ToolApprovalRequiredError,
    ToolArgumentValidationError,
    ToolConnectionFailedError,
    ToolDuplicateSuspectedError,
    ToolFailureError,
    ToolMetadataInsufficientError,
    ToolMissingConfigurationError,
    ToolPermissionDeniedError,
    ToolRateLimitedError,
    ToolTargetNotFoundError,
    ToolTemporarilyUnavailableError,
    ToolUnsupportedCapabilityError,
)

ToolMappedError = ToolFailureError | ToolArgumentValidationError

_MAP: tuple[
    tuple[
        type[WorkItemConfigurationError | WorkItemCreateError],
        type[ToolMappedError],
    ],
    ...,
] = (
    (UnsupportedCapabilityError, ToolUnsupportedCapabilityError),
    (MissingConfigurationError, ToolMissingConfigurationError),
    (PermissionDeniedError, ToolPermissionDeniedError),
    (RateLimitedError, ToolRateLimitedError),
    (ConnectionFailedError, ToolConnectionFailedError),
    (TemporarilyUnavailableError, ToolTemporarilyUnavailableError),
    (WorkItemNotFoundError, ToolTargetNotFoundError),
    (CreateValidationFailedError, ToolArgumentValidationError),
    (ClientMetadataRejectedError, ToolArgumentValidationError),
    (UnsupportedWorkItemTypeError, ToolUnsupportedCapabilityError),
    (MetadataInsufficientError, ToolMetadataInsufficientError),
    (ApprovalRequiredError, ToolApprovalRequiredError),
    (ApprovalInvalidatedError, ToolApprovalInvalidatedError),
    (AmbiguousWriteError, ToolAmbiguousWriteError),
    (DuplicateSuspectedError, ToolDuplicateSuspectedError),
)


def to_tool_failure(
    error: WorkItemConfigurationError | WorkItemCreateError,
) -> ToolMappedError:
    """Return the specific tool failure for *error* (never bare ``ToolFailureError``)."""
    for application_type, tool_type in _MAP:
        if isinstance(error, application_type):
            return tool_type()
    raise TypeError(f"unmapped work-item error type: {type(error).__name__}")
