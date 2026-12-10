"""Map typed connector failures to Jira Hub composition errors (#669)."""

from __future__ import annotations

from composition.errors import (
    JiraConnectorError,
    JiraRequestRateLimitedError,
    JiraRequestTimeoutError,
    JiraUnexpectedResponseError,
    JiraUnavailableError,
    JiraUnreachableError,
)
from domain.errors import (
    ConnectorError,
    ConnectorNetworkError,
    ConnectorProtocolError,
    ConnectorRateLimitError,
    ConnectorTimeoutError,
    ConnectorUnavailableError,
)
from infrastructure.connectors.jira.errors import JiraPaginationError

_REQUEST_MESSAGE = "The Jira request failed."


def jira_request_error(error: BaseException) -> JiraConnectorError:
    """Return a typed ``JiraConnectorError`` for a connector or OAuth transport failure.

    Order matters: pagination and rate-limit/timeout/network subclass
    ``ConnectorUnavailableError`` and must be checked before the outage branch.
    """
    failure = getattr(error, "failure", None)
    candidate = failure if isinstance(failure, ConnectorError) else error

    if isinstance(candidate, JiraPaginationError):
        return JiraConnectorError(_REQUEST_MESSAGE)

    if isinstance(candidate, ConnectorRateLimitError):
        retry_after = getattr(candidate, "retry_after_seconds", None)
        if not isinstance(retry_after, int):
            retry_after = None
        return JiraRequestRateLimitedError(
            _REQUEST_MESSAGE, retry_after_seconds=retry_after
        )

    if isinstance(candidate, ConnectorTimeoutError):
        return JiraRequestTimeoutError(_REQUEST_MESSAGE)

    if isinstance(candidate, ConnectorNetworkError):
        return JiraUnreachableError(_REQUEST_MESSAGE)

    if isinstance(candidate, ConnectorUnavailableError):
        return JiraUnavailableError(_REQUEST_MESSAGE)

    if isinstance(candidate, ConnectorProtocolError):
        return JiraUnexpectedResponseError(_REQUEST_MESSAGE)

    return JiraConnectorError(_REQUEST_MESSAGE)
