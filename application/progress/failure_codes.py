"""Map business exceptions to safe progress ``error_code`` values (ADR 0019 §3)."""

from __future__ import annotations

from application.errors import (
    GoogleDriveReauthorizationRequiredError,
    JiraReauthorizationRequiredError,
    SourceReauthorizationRequiredError,
)
from domain.errors import (
    ConfigurationBoundaryError,
    ConnectorAuthError,
    ConnectorRateLimitError,
    ConnectorUnavailableError,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ToolConnectionFailedError,
    ToolRateLimitedError,
    ToolTemporarilyUnavailableError,
    ToolUnavailableError,
    VectorStoreError,
)
from domain.progress import (
    ERROR_AUTH_FAILED,
    ERROR_INVALID_REQUEST,
    ERROR_NOT_CONFIGURED,
    ERROR_OPERATION_FAILED,
    ERROR_RATE_LIMITED,
    ERROR_UNAVAILABLE,
)

_RATE_LIMITED = (ProviderRateLimitError, ConnectorRateLimitError, ToolRateLimitedError)
_AUTH_FAILED = (
    ProviderAuthError,
    ConnectorAuthError,
    SourceReauthorizationRequiredError,
    GoogleDriveReauthorizationRequiredError,
    JiraReauthorizationRequiredError,
)
_UNAVAILABLE = (
    ProviderError,
    ConnectorUnavailableError,
    VectorStoreError,
    ToolUnavailableError,
    ToolTemporarilyUnavailableError,
    ToolConnectionFailedError,
)


def classify_failure(error: BaseException) -> str:
    """Return the safe failure code for *error*.

    The exception message is never inspected; POST error bodies remain the
    detailed answer.

    Args:
        error: Exception raised by the tracked call.

    Returns:
        One of ``rate_limited``, ``auth_failed``, ``not_configured``,
        ``unavailable``, ``invalid_request``, or ``operation_failed``.
    """
    if isinstance(error, _RATE_LIMITED):
        return ERROR_RATE_LIMITED
    if isinstance(error, _AUTH_FAILED):
        return ERROR_AUTH_FAILED
    if isinstance(error, ConfigurationBoundaryError):
        return ERROR_NOT_CONFIGURED
    if isinstance(error, _UNAVAILABLE):
        return ERROR_UNAVAILABLE
    if isinstance(error, ValueError):
        return ERROR_INVALID_REQUEST
    return ERROR_OPERATION_FAILED
