"""Map business exceptions to safe progress ``error_code`` values (ADR 0019 §3)."""

from __future__ import annotations

from application.errors import (
    GoogleDriveReauthorizationRequiredError,
    InputRejectedError,
    JiraReauthorizationRequiredError,
    SourceReauthorizationRequiredError,
)
from application.manage_documents import DuplicateContentError, VersionCandidateError
from domain.errors import (
    ConfigurationBoundaryError,
    ConnectorAuthError,
    ConnectorRateLimitError,
    ConnectorUnavailableError,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ToolApprovalConflictError,
    ToolApprovalNotFoundError,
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

CLIENT_ERRORS: tuple[type[BaseException], ...] = (
    InputRejectedError,
    DuplicateContentError,
    VersionCandidateError,
    ToolApprovalNotFoundError,
    ToolApprovalConflictError,
)
"""Outermost exceptions that map to HTTP 4xx client failures.

Only the outermost exception may yield ``invalid_request``. Cause-chain
walks use ``client_errors=None`` so a ``ValueError`` buried under a
wrapper cannot mislabel a 500 as a client error. Composition may extend
this tuple (for example with ``TestDesignValidationError``) via
``classify_failure=``.
"""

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


def _classify_one(
    error: BaseException,
    client_errors: tuple[type[BaseException], ...] | None,
) -> str:
    """Classify a single exception without walking ``__cause__``."""
    if isinstance(error, _RATE_LIMITED):
        return ERROR_RATE_LIMITED
    if isinstance(error, _AUTH_FAILED):
        return ERROR_AUTH_FAILED
    if isinstance(error, ConfigurationBoundaryError):
        return ERROR_NOT_CONFIGURED
    if isinstance(error, _UNAVAILABLE):
        return ERROR_UNAVAILABLE
    if client_errors is not None and isinstance(error, client_errors):
        return ERROR_INVALID_REQUEST
    return ERROR_OPERATION_FAILED


def classify_failure(
    error: BaseException,
    *,
    client_errors: tuple[type[BaseException], ...] = CLIENT_ERRORS,
) -> str:
    """Return the safe failure code for *error* or its wrapped cause.

    Walks ``__cause__`` (bounded, cycle-safe) so composition wrappers such as
    ``GitHubConnectorSyncError`` / ``IngestFailure`` still map to
    ``auth_failed``, ``rate_limited``, or ``unavailable`` when they wrap a
    typed domain error (ADR 0019 §3). Only the outermost exception may map to
    ``invalid_request``; nested causes are classified without client-error
    mapping so wrappers that surface as 500 stay ``operation_failed``. The
    exception message is never inspected; POST error bodies remain the
    detailed answer.

    Args:
        error: Exception raised by the tracked call.
        client_errors: Types that may map to ``invalid_request`` when they
            are the outermost exception. Defaults to :data:`CLIENT_ERRORS`.
            Pass an extended tuple from composition when pack-local client
            errors (for example ``TestDesignValidationError``) must be
            included without adding pack imports to this module.

    Returns:
        One of ``rate_limited``, ``auth_failed``, ``not_configured``,
        ``unavailable``, ``invalid_request``, or ``operation_failed``.
    """
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen and len(seen) < 8:
        seen.add(id(current))
        code = _classify_one(
            current,
            client_errors if current is error else None,
        )
        if code != ERROR_OPERATION_FAILED:
            return code
        current = current.__cause__
    return ERROR_OPERATION_FAILED
