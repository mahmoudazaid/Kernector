"""Application-layer errors."""

from domain.errors import (
    ConfigurationBoundaryError,
    ToolApprovalConflictError,
    ToolApprovalNotFoundError,
)


class ApplicationValidationError(ValueError):
    """A use-case contract invariant was violated."""


class ObservationIntegrityError(ApplicationValidationError):
    """Same-run RAG observation invariants were violated.

    Raised by ``ObservedRagRunner`` when retrieve/generation hit sharing cannot
    be confirmed. Distinct from ``InputRejectedError`` so live Judge composition
    can hard-fail only integrity breaches.
    """


class ContractRevisionNotFoundError(ApplicationValidationError):
    """A contract revision, project, or selection was missing or out of scope.

    Presentation maps this type to a sanitized 404. The message stays generic
    so callers cannot distinguish isolation denials from missing rows.
    """


class InputRejectedError(ApplicationValidationError):
    """Caller-supplied input was refused at a use-case boundary.

    The message must be display-safe copy, not diagnostic text: presentation
    maps this type to a client-facing 4xx and may render ``str(error)``
    verbatim.
    """


class UploadTooLargeError(InputRejectedError):
    """An upload exceeded the configured byte limit.

    Construct via ``for_file`` (known file size) or ``for_request`` (whole
    request / multipart pre-check without a measured file size). The message
    is class-composed so presentation may render it directly.
    """

    def __init__(self, *, limit_bytes: int, actual_bytes: int | None) -> None:
        if actual_bytes is None:
            message = f"Upload must be at most {limit_bytes} bytes."
        else:
            message = (
                f"Upload must be at most {limit_bytes} bytes; "
                f"this file is {actual_bytes} bytes."
            )
        super().__init__(message)
        self.limit_bytes = limit_bytes
        self.actual_bytes = actual_bytes

    @classmethod
    def for_file(cls, *, limit_bytes: int, actual_bytes: int) -> "UploadTooLargeError":
        """Reject when a measured file (or stream total) exceeds the limit."""
        return cls(limit_bytes=limit_bytes, actual_bytes=actual_bytes)

    @classmethod
    def for_request(cls, *, limit_bytes: int) -> "UploadTooLargeError":
        """Reject a whole-request pre-check without asserting a file size."""
        return cls(limit_bytes=limit_bytes, actual_bytes=None)


class ConfigurationError(ConfigurationBoundaryError):
    """A required piece of environment configuration is missing or invalid.

    Subclasses ``ConfigurationBoundaryError`` (a ``RuntimeError``), not
    ``ValueError``: an absent credential is an environment failure rather than a
    contract violation, and ``ApplicationValidationError`` already owns the
    ``ValueError`` branch. Raised at the composition root, which maps an
    adapter's own configuration exception onto this type; ordinary adapter
    failures keep their own error type.
    """


class MissingProviderCredentialsError(ConfigurationError):
    """LLM provider credentials or endpoint required for chat/agent are missing."""


class OllamaNotConfiguredError(ConfigurationError):
    """``OLLAMA_BASE_URL`` is absent from runtime settings."""


class GoogleDriveNotConfiguredError(ConfigurationError):
    """Drive folder ID or service-account path is absent from runtime settings."""


class GoogleDriveOAuthNotConfiguredError(ConfigurationError):
    """User OAuth client ID, secret, or redirect URI is absent."""


class GoogleDriveNotConnectedError(ConfigurationError):
    """No user OAuth grant is stored for Google Drive."""


class GoogleDriveReauthorizationRequiredError(ConfigurationError):
    """The stored refresh token was revoked or is no longer valid."""


class GoogleDriveSelectionRequiredError(ConfigurationError):
    """A user grant exists but no Drive folder or file roots are saved."""


class GitHubNotConfiguredError(ConfigurationError):
    """GitHub owner/repo or token is absent from runtime settings."""


class GitHubOAuthNotConfiguredError(ConfigurationError):
    """User OAuth client ID, secret, or redirect URI is absent."""


class SourceNotConnectedError(ConfigurationError):
    """A live source has no usable authorization grant."""


class SourceReauthorizationRequiredError(ConfigurationError):
    """A live source grant exists but the provider rejected it; reconnect."""


class GitHubNotConnectedError(SourceNotConnectedError):
    """No user OAuth grant is stored for GitHub."""


class GitHubSelectionRequiredError(ConfigurationError):
    """A user grant exists but no repository (and optional project) is saved."""


class GitHubReauthorizationRequiredError(SourceReauthorizationRequiredError):
    """The stored GitHub token was revoked or is no longer valid."""


class JiraNotConnectedError(ConfigurationError):
    """No Atlassian grant is stored for Jira."""


class JiraSiteSelectionRequiredError(ConfigurationError):
    """The grant can read several Jira sites and none is selected yet."""


class JiraSelectionRequiredError(ConfigurationError):
    """A Jira site is selected but no projects are saved for sync."""


class JiraReauthorizationRequiredError(ConfigurationError):
    """The Atlassian grant or site access was revoked; the user must reconnect."""


class JiraDataCenterCredentialsRejectedError(JiraReauthorizationRequiredError):
    """The Jira Data Center instance rejected the configured Personal Access Token."""


class JiraTokenRejectedError(JiraDataCenterCredentialsRejectedError):
    """Connect rejected a candidate PAT (401/403); distinct from stored-credential reauth."""


class JiraBaseUrlInvalidError(ConfigurationError):
    """Connect probe found no Jira REST API at the configured base URL."""


class JiraSetupRequiredError(ConfigurationError):
    """Jira Data Center base URL or token is missing."""


class JiraOAuthAppNotConfiguredError(ConfigurationError):
    """Deployment Jira OAuth application settings are missing or incomplete (#570)."""


class JiraInsecureBaseUrlError(ConfigurationError):
    """Workspace Data Center base URL is http://; Workspace Admin must switch to HTTPS (#570)."""


class JiraDataCenterModeError(ConfigurationError):
    """A Jira Cloud-only operation (OAuth, site selection) was called in Data Center mode."""


class JiraEditionNotSelectedError(ConfigurationError):
    """Hub Jira mutation requires a workspace edition, but none is configured."""


class XrayUnauthorizedDestinationError(ConfigurationError):
    """Xray destination site/instance or project is outside the authorized intersection."""


class JiraStaleConfigurationVersionError(ConfigurationError):
    """Hub Jira configuration PUT used a stale ``expected_version`` (CAS conflict)."""


class JiraDisconnectRequiredError(ConfigurationError):
    """Edition or DC URL cannot change while a Cloud grant or DC credential exists."""


class JiraDataCenterInstanceRebindRequiredError(ConfigurationError):
    """Admin ``JIRA_DC_BASE_URL`` no longer matches the Hub credential's configured instance."""


class JiraDataCenterHubCredentialModeError(ConfigurationError):
    """A Hub-only or env-only Data Center credential operation was called in the wrong mode."""


class SourceItemNotFoundError(RuntimeError):
    """A live source has no item at the requested locator (or hides it from the grant)."""


class InsufficientEvidenceError(RuntimeError):
    """A grounded use case found no retrieval hits above the relevance threshold.

    Expected outcome for flows such as requirements analysis where the caller
    supplied valid input but the corpus has nothing relevant enough to ground
    a model call. Presentation maps this type to a fixed user-safe sentence;
    diagnostic detail belongs on ``__cause__`` alone.
    """
