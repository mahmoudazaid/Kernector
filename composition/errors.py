"""Composition-facing errors translated from infrastructure adapters."""

from __future__ import annotations

from typing import Literal

DocumentPartialOperation = Literal["create", "update_document_version", "delete"]


class KnowledgeLoadError(RuntimeError):
    """The configured knowledge input could not be loaded."""


class DocumentUploadError(RuntimeError):
    """An uploaded document could not be extracted or stored for ingestion.

    Wraps domain, extraction, and vector-store failures so presentation never
    imports infrastructure exception types. Subclassing ``RuntimeError`` (like
    ``KnowledgeLoadError``) means the original ``ValueError``-ness of a
    ``DomainValidationError`` is discarded; presentation catches this type by
    name, so nothing depends on the discarded base.
    """


class DocumentContentError(DocumentUploadError):
    """The uploaded file has no extractable text layer.

    Distinct from other extraction failures so HTTP can return 422 instead of
    a generic operational 500 — the caller supplied a file that cannot be
    ingested as written, not a transient store or provider fault.
    """


class DocumentOperationError(RuntimeError):
    """Uploaded-document list/create/replace/delete failed after translation.

    Wraps application management failures (unknown document, partial delete,
    degraded replace recovery) so presentation stays free of infrastructure
    exception types while still seeing honest, retryable outcomes.

    Plain instances mean nothing was mutated: the operation stopped before it
    touched the catalog or the vector store, so there is nothing to reconcile.
    """


class UnknownUploadedDocumentError(DocumentOperationError):
    """Replace targeted a source ID that is not in the uploaded-document catalog."""


class MissingUploadContentError(DocumentOperationError):
    """An uploaded-document row has no stored original upload payload."""


class UnsupportedPreviewFormatError(DocumentOperationError):
    """Stored bytes exist but the catalog content_format has no preview media type."""


class PartialDocumentOperationError(DocumentOperationError):
    """The operation stopped midway and left catalog/vector state to reconcile.

    Separate from its base so presentation can tell the user to retry only when
    a retry is actually needed. Telling someone a catalog row is stranded after
    a failure that never opened the store sends them looking for damage that
    does not exist.
    """

    def __init__(
        self,
        message: str = "",
        *,
        operation: DocumentPartialOperation,
    ) -> None:
        super().__init__(message)
        self.operation = operation


class ConnectorSyncError(RuntimeError):
    """A connector sync failed at the run level.

    Args:
        message (str): Human-readable failure. Defaults to a provider-neutral
            description. Connector-specific wording belongs at the call site.
    """

    def __init__(self, message: str = "The connector sync failed.") -> None:
        super().__init__(message)


class GitHubConnectorSyncError(ConnectorSyncError):
    """A GitHub connector sync failed at the run level."""


class GitHubConnectorError(RuntimeError):
    """A GitHub browse or picker call failed without exposing provider details."""


class JiraConnectorSyncError(ConnectorSyncError):
    """A Jira connector sync failed at the run level."""


class JiraIssueLimitExceededError(JiraConnectorSyncError):
    """The selected Jira projects exceed ``JIRA_MAX_ISSUES``; nothing was changed."""


class JiraConnectorError(RuntimeError):
    """A Jira site, project, or picker call failed without exposing provider details."""


class JiraRequestRateLimitedError(JiraConnectorError):
    """Jira rejected the call due to rate limiting (HTTP 429)."""

    def __init__(
        self, message: str, *, retry_after_seconds: int | None = None
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class JiraRequestTimeoutError(JiraConnectorError):
    """Jira did not respond before the request timed out."""


class JiraUnreachableError(JiraConnectorError):
    """DNS, TLS, VPN, or other transport failure prevented reaching Jira."""


class JiraUnavailableError(JiraConnectorError):
    """Jira returned a temporary server error (HTTP 5xx)."""


class JiraUnexpectedResponseError(JiraConnectorError):
    """Jira returned a redirect or non-API response instead of JSON."""


class GoogleDriveConnectorError(RuntimeError):
    """A Drive browse or selection call failed without exposing provider details."""
