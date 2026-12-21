"""RFC 9457 Problem Details mapping for the HTTP presentation adapter."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from application.errors import (
    ApplicationValidationError,
    ConfigurationError,
    ContractRevisionNotFoundError,
    GitHubNotConnectedError,
    GitHubReauthorizationRequiredError,
    GitHubSelectionRequiredError,
    GoogleDriveNotConfiguredError,
    GoogleDriveNotConnectedError,
    GoogleDriveOAuthNotConfiguredError,
    GoogleDriveReauthorizationRequiredError,
    GoogleDriveSelectionRequiredError,
    InputRejectedError,
    InsufficientEvidenceError,
    JiraBaseUrlInvalidError,
    JiraDataCenterCredentialsRejectedError,
    JiraDataCenterModeError,
    JiraDisconnectRequiredError,
    JiraEditionNotSelectedError,
    JiraInsecureBaseUrlError,
    JiraNotConnectedError,
    JiraReauthorizationRequiredError,
    JiraSelectionRequiredError,
    JiraSetupRequiredError,
    JiraTokenRejectedError,
    JiraSiteSelectionRequiredError,
    JiraStaleConfigurationVersionError,
    MissingProviderCredentialsError,
    OllamaNotConfiguredError,
    SourceItemNotFoundError,
    SourceNotConnectedError,
    SourceReauthorizationRequiredError,
    ToolApprovalConflictError,
    ToolApprovalNotFoundError,
    UploadTooLargeError,
    XrayUnauthorizedDestinationError,
)
from application.manage_documents import (
    DuplicateContentError,
    PartialCreateFailure,
    VersionCandidateError,
)
from application.providers.reindex_guard import ReindexRequired
from application.submit_response_feedback import FeedbackNotFoundError
from application.sync.vector_store_consistency import VectorStoreOutOfSync
from composition.errors import (
    ConnectorSyncError,
    DocumentContentError,
    DocumentOperationError,
    DocumentUploadError,
    GitHubConnectorError,
    GitHubConnectorSyncError,
    GoogleDriveConnectorError,
    JiraConnectorError,
    JiraConnectorSyncError,
    JiraIssueLimitExceededError,
    JiraRequestRateLimitedError,
    JiraRequestTimeoutError,
    JiraUnexpectedResponseError,
    JiraUnavailableError,
    JiraUnreachableError,
    KnowledgeLoadError,
    MissingUploadContentError,
    PartialDocumentOperationError,
    UnknownUploadedDocumentError,
    UnsupportedPreviewFormatError,
)
from composition.software_delivery.chat import ToolRunFailedError
from composition.test_design.errors import (
    TestDesignEvidenceChangedError,
    TestDesignExportFailedError,
    TestDesignNotFoundError,
    TestDesignUnavailableError,
    TestDesignValidationError,
    TestDesignVersionConflictError,
)
from domain.errors import (
    ConfigurationBoundaryError,
    ConnectorAuthError,
    ConnectorError,
    ConnectorNetworkError,
    ConnectorNotFoundError,
    ConnectorRateLimitError,
    ConnectorTimeoutError,
    ConnectorUnavailableError,
    DomainValidationError,
    ProviderAuthError,
    ProviderCreditsError,
    ProviderError,
    ProviderModelUnavailableError,
    ProviderNetworkError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ToolFailureError,
    VectorStoreError,
)
from domain.mcp_access.errors import (
    AccessProfileNotFoundError,
    InvalidAccessProfileExpirationError,
    IsolationUnsafeToolError,
    ProjectNotInWorkspaceError,
)
from domain.providers.errors import (
    CredentialInactiveError,
    CredentialNotFoundError,
    CredentialVaultError,
    ProfileActivationError,
    ProfileCredentialError,
    ProfileError,
    ProfileNotFoundError,
)
from domain.project.errors import (
    AssociationExistsError,
    AssociationNotFoundError,
    ComponentNotFoundError,
    ProjectAccessDeniedError,
    ProjectInputError,
    ProjectNotFoundError,
    ProjectRecordVersionConflictError,
    ProjectSlugTakenError,
    SharedScopeConfirmationRequiredError,
)
from domain.relationship.errors import ArtifactNotVisibleError
from presentation.failure_messages import (
    OPERATIONAL_FAILURE_MESSAGE,
    PROVIDER_AUTH_FAILURE_MESSAGE,
    PROVIDER_CREDITS_FAILURE_MESSAGE,
    PROVIDER_FAILURE_MESSAGE,
    PROVIDER_MODEL_UNAVAILABLE_FAILURE_MESSAGE,
    PROVIDER_NETWORK_FAILURE_MESSAGE,
    PROVIDER_RATE_LIMIT_FAILURE_MESSAGE,
    PROVIDER_TIMEOUT_FAILURE_MESSAGE,
    TOOL_FAILURE_MESSAGE,
)

_CONFIGURATION_FAILURE_DETAIL = "The service is not configured correctly."
_MISSING_PROVIDER_CREDENTIALS_DETAIL = (
    "Required LLM provider credentials are missing. Check server configuration."
)
_WORKSPACE_AI_PROFILE_NOT_FOUND_DETAIL = (
    "No active AI model profile is configured for this workspace."
)
_WORKSPACE_AI_PROFILE_INVALID_DETAIL = (
    "The workspace AI model profile cannot be used."
)
_INSUFFICIENT_EVIDENCE_DETAIL = "Not enough relevant knowledge was found."
_FEEDBACK_NOT_FOUND_DETAIL = "No feedback found for this response."
_TEST_DESIGN_UNAVAILABLE_DETAIL = "Test Design is not available."
_TEST_DESIGN_NOT_FOUND_DETAIL = "Test design draft was not found."
_TEST_DESIGN_VERSION_CONFLICT_DETAIL = (
    "The draft was updated elsewhere. Reload or retry with the latest version."
)
_TEST_DESIGN_VALIDATION_DETAIL = "The test-design request was invalid."
_PROJECT_PROBLEMS: dict[type[Exception], tuple[str, str, int, str]] = {
    ProjectNotFoundError: (
        "project_not_found",
        "Project not found",
        404,
        "The project was not found in this workspace.",
    ),
    ProjectAccessDeniedError: (
        "project_not_found",
        "Project not found",
        404,
        "The project was not found in this workspace.",
    ),
    ArtifactNotVisibleError: (
        "artifact_not_found",
        "Artifact not found",
        404,
        "The artifact key is not visible in this project.",
    ),
    AssociationNotFoundError: (
        "association_not_found",
        "Association not found",
        404,
        "The project has no association for this scope.",
    ),
    ComponentNotFoundError: (
        "component_not_found",
        "Component not found",
        404,
        "The project has no such component.",
    ),
    ProjectRecordVersionConflictError: (
        "project_version_conflict",
        "Version conflict",
        409,
        "The record was updated elsewhere. Reload and retry with the latest version.",
    ),
    AssociationExistsError: (
        "association_exists",
        "Association exists",
        409,
        "The project already has an association for this scope.",
    ),
    ProjectSlugTakenError: (
        "project_slug_taken",
        "Project slug taken",
        409,
        "Another project in this workspace already uses this slug.",
    ),
    ProjectNotInWorkspaceError: (
        "project_not_found",
        "Project not found",
        404,
        "The project was not found in this workspace.",
    ),
    AccessProfileNotFoundError: (
        "mcp_access_profile_not_found",
        "MCP access profile not found",
        404,
        "The MCP access profile was not found in this workspace.",
    ),
    IsolationUnsafeToolError: (
        "mcp_tool_isolation_unsafe",
        "Tool cannot guarantee isolation",
        422,
        "One or more tools cannot guarantee project isolation and cannot be allowlisted.",
    ),
    InvalidAccessProfileExpirationError: (
        "mcp_access_profile_invalid_expiration",
        "Invalid MCP access profile expiration",
        422,
        "expires_at must be a future ISO-8601 timestamp.",
    ),
}
_TEST_DESIGN_EVIDENCE_CHANGED_DETAIL = (
    "The source issue evidence changed since coverage was confirmed. "
    "Reconfirm coverage against the current issue, then generate again."
)
_CONNECTOR_AUTH_DETAIL = "The connector rejected the credentials or permissions."
_CONNECTOR_NOT_FOUND_DETAIL = "The requested connector resource was not found."
_CONNECTOR_RATE_LIMIT_DETAIL = "The connector rate limit was exceeded."
_CONNECTOR_TIMEOUT_DETAIL = "The connector request timed out."
_CONNECTOR_NETWORK_DETAIL = "The connector network request failed."
_CONNECTOR_UNAVAILABLE_DETAIL = "The connector is temporarily unavailable."
_CONNECTOR_REQUEST_FAILED_DETAIL = "The connector request failed."
_JIRA_TIMEOUT_DETAIL = "Jira took too long to respond. Try again."
_JIRA_UNREACHABLE_DETAIL = (
    "Kernector can't reach Jira. Check the Jira URL and your VPN or network connection."
)
_JIRA_UNAVAILABLE_DETAIL = "Jira is temporarily unavailable. Try again later."
_JIRA_UNEXPECTED_RESPONSE_DETAIL = (
    "Jira returned a web page instead of API data. Check the Jira URL, or ask your "
    "Jira admin whether API access goes through SSO."
)
_JIRA_BASE_URL_INVALID_DETAIL = (
    "No Jira API was found at this URL. Enter the Jira base URL without `/rest`."
)
_JIRA_TOKEN_REJECTED_DETAIL = (
    "Jira rejected this token. Check that it is correct, has not expired and has "
    "the required permissions."
)
_JIRA_REQUEST_FAILED_DETAIL = "The Jira request failed."


# Cap Retry-After so garbage headers (e.g. INT64_MAX) never become e+17 minutes.
_MAX_JIRA_RETRY_AFTER_SECONDS = 7 * 24 * 60 * 60


def _format_duration_parts(total_seconds: int) -> str:
    days, rem = divmod(total_seconds, 24 * 60 * 60)
    hours, rem = divmod(rem, 60 * 60)
    minutes, seconds = divmod(rem, 60)
    parts: list[str] = []
    for count, singular in (
        (days, "day"),
        (hours, "hour"),
        (minutes, "minute"),
        (seconds, "second"),
    ):
        if count <= 0:
            continue
        unit = singular if count == 1 else f"{singular}s"
        parts.append(f"{count} {unit}")
    return " ".join(parts)


def _jira_rate_limit_detail(retry_after_seconds: int | None) -> str:
    if (
        isinstance(retry_after_seconds, int)
        and 0 < retry_after_seconds <= _MAX_JIRA_RETRY_AFTER_SECONDS
    ):
        wait = f"Try again in {_format_duration_parts(retry_after_seconds)}."
    else:
        wait = "Wait a few minutes, then try again."
    return (
        "Jira is limiting requests from your account. "
        f"{wait} If this keeps happening, ask your Jira admin whether your "
        "account can use the REST API."
    )
_INTERNAL_FAILURE_DETAIL = "An unexpected error occurred."
_VALIDATION_TITLE = "Request validation failed"
_PROBLEM_BASE = "https://kernector.dev/problems"
_DOCUMENT_PARTIAL_FALLBACK = (
    "The document operation did not finish; retry or delete the document."
)

DOCUMENT_NOT_FOUND_DETAIL = "The requested document was not found."
DOCUMENT_CONTENT_UNAVAILABLE_DETAIL = "no stored content for this document"
DOCUMENT_PREVIEW_UNSUPPORTED_DETAIL = (
    "Preview is not available for this document format."
)
DOCUMENT_UNREADABLE_DETAIL = (
    "The uploaded file has no extractable text. "
    "Try a different file or export it as plain text or Markdown."
)
MISSING_UPLOAD_FILE_DETAIL = "Choose a document to upload before submitting."
DOCUMENT_PARTIAL_DETAILS = {
    "create": PartialCreateFailure.MESSAGE,
    "update_document_version": (
        "Version update did not complete; retry the confirmed update or Delete."
    ),
    "delete": "Retry Delete to finish removing the catalog row.",
}


class UnsupportedDocumentTypeError(RuntimeError):
    """Upload suffix is outside the supported set."""

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


class MissingUploadFileError(RuntimeError):
    """Multipart upload omitted the file or sent zero bytes."""

    def __init__(self) -> None:
        self.detail = MISSING_UPLOAD_FILE_DETAIL
        super().__init__(self.detail)


class ProblemError(BaseModel):
    """Field-level Problem Details extension entry."""

    pointer: str
    detail: str


class DuplicateContentCandidate(BaseModel):
    """One existing document reported by a ``duplicate_content`` Problem."""

    source_id: str
    source_type: str
    file_name: str
    updated_at: str


class Problem(BaseModel):
    """RFC 9457 Problem Details plus Kernector extensions."""

    type: str
    title: str
    status: int
    detail: str
    code: str
    instance: str | None = None
    request_id: str | None = None
    errors: list[ProblemError] | None = None
    candidates: list[DuplicateContentCandidate] | None = None


_PROBLEM_MEDIA_TYPE = "application/problem+json"

_PROBLEM_STATUS_DESCRIPTIONS: dict[int, str] = {
    401: "Unauthorized",
    404: "Not found",
    405: "Method not allowed",
    409: "Conflict",
    413: "Payload too large",
    422: "Validation error",
    500: "Server error",
    502: "Provider error",
}


def problem_responses(*status_codes: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI response map declaring ``application/problem+json`` only.

    Uses a ``$ref`` to ``Problem``. Call :func:`register_problem_schemas` from
    the app OpenAPI generator so the model is present under
    ``components.schemas`` — a bare ``$ref`` does not register it.
    """
    responses: dict[int | str, dict[str, Any]] = {}
    for code in status_codes:
        description = _PROBLEM_STATUS_DESCRIPTIONS.get(code, "Error")
        responses[code] = {
            "description": description,
            "content": {
                _PROBLEM_MEDIA_TYPE: {
                    "schema": {"$ref": "#/components/schemas/Problem"}
                }
            },
        }
    return responses


def register_problem_schemas(components_schemas: dict) -> None:
    """Merge ``Problem`` / ``ProblemError`` into an OpenAPI components map."""
    raw = Problem.model_json_schema(
        ref_template="#/components/schemas/{model}"
    )
    for name, subschema in raw.pop("$defs", {}).items():
        components_schemas.setdefault(name, subschema)
    components_schemas.setdefault("Problem", raw)


def problem_from_exception(
    exc: BaseException,
    *,
    instance: str | None = None,
    request_id: str | None = None,
) -> Problem:
    """Map a domain/application/composition failure to sanitized Problem Details.

    Human-readable fields never include tracebacks, vendor bodies, prompts,
    document content, or ``repr`` of rejected values. Client field errors are
    already handled as 422 by Pydantic via :func:`problem_from_validation_errors`.
    ``UploadTooLargeError`` (an ``InputRejectedError`` subclass) maps to 413
    with the class-composed byte-limit sentence. Other ``InputRejectedError``
    rejections map to 422 with the boundary-authored ``str(error)``. Plain
    ``ApplicationValidationError`` / ``DomainValidationError`` that reach this
    mapper are internal contract violations (usually ``__post_init__`` invariants)
    and map to 500 with the fixed operational sentence. Provider/tool/store
    failures use their fixed category sentences.
    """
    if isinstance(exc, UploadTooLargeError):
        return _problem(
            code="upload_too_large",
            title="Upload too large",
            status=413,
            detail=str(exc),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, DuplicateContentError):
        return _problem(
            code="duplicate_content",
            title="Duplicate content",
            status=409,
            detail="This file matches an existing document in the workspace.",
            instance=instance,
            request_id=request_id,
            candidates=[
                DuplicateContentCandidate(
                    source_id=candidate.reference.source_id,
                    source_type=candidate.reference.source_type,
                    file_name=candidate.file_name,
                    updated_at=candidate.updated_at.isoformat(),
                )
                for candidate in exc.candidates
            ],
        )
    if isinstance(exc, VersionCandidateError):
        return _problem(
            code="version_candidates",
            title="Possible document version",
            status=409,
            detail=(
                "A document with the same file name already exists. "
                "Choose replace existing version, keep as separate, or cancel."
            ),
            instance=instance,
            request_id=request_id,
            candidates=[
                DuplicateContentCandidate(
                    source_id=candidate.reference.source_id,
                    source_type=candidate.reference.source_type,
                    file_name=candidate.file_name,
                    updated_at=candidate.updated_at.isoformat(),
                )
                for candidate in exc.candidates
            ],
        )
    if isinstance(exc, ContractRevisionNotFoundError):
        return _problem(
            code="not_found",
            title="Not found",
            status=404,
            detail="The requested resource was not found.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, InputRejectedError):
        return _problem(
            code="invalid_query",
            title="Invalid query",
            status=422,
            detail=str(exc),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, MissingUploadFileError):
        return _problem(
            code="missing_upload_file",
            title="Missing upload file",
            status=422,
            detail=exc.detail,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, UnsupportedDocumentTypeError):
        return _problem(
            code="unsupported_document_type",
            title="Unsupported document type",
            status=422,
            detail=exc.detail,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, UnknownUploadedDocumentError):
        return _problem(
            code="document_not_found",
            title="Document not found",
            status=404,
            detail=DOCUMENT_NOT_FOUND_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, FeedbackNotFoundError):
        return _problem(
            code="feedback_not_found",
            title="Feedback not found",
            status=404,
            detail=_FEEDBACK_NOT_FOUND_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, MissingUploadContentError):
        return _problem(
            code="document_content_unavailable",
            title="Document content unavailable",
            status=404,
            detail=DOCUMENT_CONTENT_UNAVAILABLE_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, UnsupportedPreviewFormatError):
        return _problem(
            code="document_preview_unsupported",
            title="Document preview unsupported",
            status=422,
            detail=DOCUMENT_PREVIEW_UNSUPPORTED_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, DocumentContentError):
        return _problem(
            code="document_unreadable",
            title="Document unreadable",
            status=422,
            detail=DOCUMENT_UNREADABLE_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, PartialDocumentOperationError):
        return _problem(
            code="document_partial_failure",
            title="Document partial failure",
            status=409,
            detail=DOCUMENT_PARTIAL_DETAILS.get(
                exc.operation, _DOCUMENT_PARTIAL_FALLBACK
            ),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ToolApprovalNotFoundError):
        return _problem(
            code="tool_approval_not_found",
            title="Pending approval not found",
            status=404,
            detail=str(exc) or "No pending approval for this conversation.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ToolApprovalConflictError):
        return _problem(
            code="tool_approval_conflict",
            title="Approval decision conflict",
            status=409,
            detail=str(exc) or "This approval was already decided differently.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, SharedScopeConfirmationRequiredError):
        return _problem(
            code="shared_scope_confirmation_required",
            title="Shared scope confirmation required",
            status=409,
            detail=(
                "This scope is already confirmed in other projects; list them in "
                "acknowledged_shared_with to share it."
            ),
            instance=instance,
            request_id=request_id,
            errors=[
                ProblemError(pointer="/acknowledged_shared_with", detail=project_id)
                for project_id in exc.project_ids
            ],
        )
    if isinstance(exc, ProjectInputError):
        return _problem(
            code="project_invalid_input",
            title="Invalid project input",
            status=422,
            detail=str(exc),
            instance=instance,
            request_id=request_id,
        )
    for project_error, (code, title, status, detail) in _PROJECT_PROBLEMS.items():
        if isinstance(exc, project_error):
            return _problem(
                code=code,
                title=title,
                status=status,
                detail=detail,
                instance=instance,
                request_id=request_id,
            )
    if isinstance(exc, (ApplicationValidationError, DomainValidationError)):
        return _problem(
            code="operational_error",
            title="Operational error",
            status=500,
            detail=OPERATIONAL_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, InsufficientEvidenceError):
        return _problem(
            code="insufficient_evidence",
            title="Insufficient evidence",
            status=422,
            detail=_INSUFFICIENT_EVIDENCE_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, TestDesignUnavailableError):
        return _problem(
            code="test_design_unavailable",
            title="Test Design unavailable",
            status=404,
            detail=_TEST_DESIGN_UNAVAILABLE_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, TestDesignNotFoundError):
        return _problem(
            code="test_design_not_found",
            title="Test design draft not found",
            status=404,
            detail=_TEST_DESIGN_NOT_FOUND_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, TestDesignVersionConflictError):
        return _problem(
            code="test_design_version_conflict",
            title="Test design version conflict",
            status=409,
            detail=_TEST_DESIGN_VERSION_CONFLICT_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, TestDesignExportFailedError):
        return _problem(
            code="xray_export_failed",
            title="Xray export failed",
            status=502,
            detail=str(exc),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, TestDesignEvidenceChangedError):
        return _problem(
            code="test_design_evidence_changed",
            title="Test design evidence changed",
            status=409,
            detail=_TEST_DESIGN_EVIDENCE_CHANGED_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, TestDesignValidationError):
        return _problem(
            code="validation_error",
            title="Validation error",
            status=422,
            detail=_TEST_DESIGN_VALIDATION_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, OllamaNotConfiguredError):
        return _problem(
            code="ollama_unconfigured",
            title="Ollama not configured",
            status=409,
            detail="Ollama base URL is not configured on the server.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GoogleDriveNotConfiguredError):
        return _problem(
            code="google_drive_unconfigured",
            title="Google Drive not configured",
            status=409,
            detail="Google Drive is not configured on the server.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GoogleDriveOAuthNotConfiguredError):
        return _problem(
            code="google_drive_oauth_unconfigured",
            title="Google Drive OAuth not configured",
            status=409,
            detail="Google Drive OAuth is not configured on the server.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GoogleDriveNotConnectedError):
        return _problem(
            code="google_drive_not_connected",
            title="Google Drive not connected",
            status=409,
            detail="Google Drive is not connected.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GoogleDriveReauthorizationRequiredError):
        return _problem(
            code="google_drive_reauthorization_required",
            title="Google Drive reauthorization required",
            status=409,
            detail="Google Drive authorization was revoked. Connect again.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GoogleDriveSelectionRequiredError):
        return _problem(
            code="google_drive_selection_required",
            title="Google Drive selection required",
            status=409,
            detail="Select Google Drive folders or files before syncing.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GoogleDriveConnectorError):
        return _problem(
            code="google_drive_request_failed",
            title="Google Drive request failed",
            status=502,
            detail="The Google Drive request failed.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GitHubNotConnectedError):
        return _problem(
            code="github_not_connected",
            title="GitHub not connected",
            status=409,
            detail="GitHub is not connected.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, SourceNotConnectedError):
        return _problem(
            code="source_not_connected",
            title="Source not connected",
            status=409,
            detail="The source is not connected.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GitHubSelectionRequiredError):
        return _problem(
            code="github_selection_required",
            title="GitHub selection required",
            status=409,
            detail="Select a GitHub repository or project before syncing.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GitHubReauthorizationRequiredError):
        return _problem(
            code="github_reauthorization_required",
            title="GitHub reauthorization required",
            status=409,
            detail="GitHub authorization was revoked. Connect again.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GitHubConnectorError):
        return _problem(
            code="github_request_failed",
            title="GitHub request failed",
            status=502,
            detail="The GitHub request failed.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraNotConnectedError):
        return _problem(
            code="jira_not_connected",
            title="Jira not connected",
            status=409,
            detail="Jira is not connected.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraSiteSelectionRequiredError):
        return _problem(
            code="jira_site_selection_required",
            title="Jira site selection required",
            status=409,
            detail="Select a Jira site first.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraSelectionRequiredError):
        return _problem(
            code="jira_selection_required",
            title="Jira selection required",
            status=409,
            detail="Select Jira projects before syncing.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraDataCenterModeError):
        return _problem(
            code="jira_data_center_mode",
            title="Jira Data Center mode",
            status=409,
            detail=(
                "Jira runs in Data Center mode; OAuth and site selection are unavailable."
            ),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraEditionNotSelectedError):
        return _problem(
            code="jira_edition_not_selected",
            title="Jira edition not selected",
            status=409,
            detail="Select a Jira edition for this workspace before continuing.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, XrayUnauthorizedDestinationError):
        return _problem(
            code="xray_unauthorized_destination",
            title="Xray destination not authorized",
            status=403,
            detail=(
                "The Xray destination project is not authorized for this "
                "workspace connection."
            ),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraStaleConfigurationVersionError):
        return _problem(
            code="stale_configuration_version",
            title="Stale configuration version",
            status=409,
            detail="Jira configuration was updated elsewhere; refresh and retry.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraDisconnectRequiredError):
        return _problem(
            code="jira_disconnect_required",
            title="Jira disconnect required",
            status=409,
            detail=(
                "Disconnect the current Jira connection before changing edition "
                "or Data Center URL."
            ),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraInsecureBaseUrlError):
        return _problem(
            code="jira_insecure_base_url",
            title="Jira HTTPS required",
            status=409,
            detail=(
                "This workspace's Jira Data Center URL uses HTTP. Ask a "
                "Workspace Admin to update the URL to HTTPS before continuing."
            ),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraBaseUrlInvalidError):
        return _problem(
            code="jira_base_url_invalid",
            title="Jira base URL invalid",
            status=409,
            detail=_JIRA_BASE_URL_INVALID_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraSetupRequiredError):
        return _problem(
            code="jira_setup_required",
            title="Jira setup required",
            status=409,
            detail=(
                "Finish Jira setup for this workspace: a Workspace Admin sets "
                "the Hub edition and Data Center URL when needed, then "
                "connects with OAuth or a Personal Access Token; a System "
                "Admin configures the Cloud or Data Center OAuth app under "
                "Settings → Jira when OAuth is required."
            ),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraTokenRejectedError):
        return _problem(
            code="jira_reauthorization_required",
            title="Jira reauthorization required",
            status=409,
            detail=_JIRA_TOKEN_REJECTED_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraDataCenterCredentialsRejectedError):
        return _problem(
            code="jira_reauthorization_required",
            title="Jira reauthorization required",
            status=409,
            detail="Jira Data Center rejected the Hub credential. Reconnect from the Hub.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraReauthorizationRequiredError):
        return _problem(
            code="jira_reauthorization_required",
            title="Jira reauthorization required",
            status=409,
            detail="Jira authorization was revoked. Connect again.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, SourceReauthorizationRequiredError):
        return _problem(
            code="source_reauthorization_required",
            title="Source reauthorization required",
            status=409,
            detail="The source authorization was rejected. Connect again.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraConnectorError):
        if isinstance(exc, JiraRequestRateLimitedError):
            detail = _jira_rate_limit_detail(exc.retry_after_seconds)
        elif isinstance(exc, JiraRequestTimeoutError):
            detail = _JIRA_TIMEOUT_DETAIL
        elif isinstance(exc, JiraUnreachableError):
            detail = _JIRA_UNREACHABLE_DETAIL
        elif isinstance(exc, JiraUnavailableError):
            detail = _JIRA_UNAVAILABLE_DETAIL
        elif isinstance(exc, JiraUnexpectedResponseError):
            detail = _JIRA_UNEXPECTED_RESPONSE_DETAIL
        else:
            detail = _JIRA_REQUEST_FAILED_DETAIL
        return _problem(
            code="jira_request_failed",
            title="Jira request failed",
            status=502,
            detail=detail,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraIssueLimitExceededError):
        return _problem(
            code="jira_issue_limit_exceeded",
            title="Jira issue limit exceeded",
            status=502,
            detail=(
                "The selected Jira projects exceed the configured issue limit. "
                "Select fewer projects or raise JIRA_MAX_ISSUES."
            ),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, JiraConnectorSyncError):
        return _problem(
            code="connector_sync_failed",
            title="Connector sync failed",
            status=502,
            detail="The Jira connector sync failed.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ConnectorAuthError):
        return _problem(
            code="connector_auth_failed",
            title="Connector authentication failed",
            status=502,
            detail=_CONNECTOR_AUTH_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, (ConnectorNotFoundError, SourceItemNotFoundError)):
        return _problem(
            code="connector_not_found",
            title="Connector resource not found",
            status=404,
            detail=_CONNECTOR_NOT_FOUND_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ConnectorRateLimitError):
        return _problem(
            code="connector_rate_limited",
            title="Connector rate limited",
            status=502,
            detail=_CONNECTOR_RATE_LIMIT_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ConnectorTimeoutError):
        return _problem(
            code="connector_timeout",
            title="Connector timeout",
            status=502,
            detail=_CONNECTOR_TIMEOUT_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ConnectorNetworkError):
        return _problem(
            code="connector_network_error",
            title="Connector network error",
            status=502,
            detail=_CONNECTOR_NETWORK_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ConnectorUnavailableError):
        return _problem(
            code="connector_unavailable",
            title="Connector unavailable",
            status=502,
            detail=_CONNECTOR_UNAVAILABLE_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ConnectorError):
        return _problem(
            code="connector_request_failed",
            title="Connector request failed",
            status=502,
            detail=_CONNECTOR_REQUEST_FAILED_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, GitHubConnectorSyncError):
        return _problem(
            code="connector_sync_failed",
            title="Connector sync failed",
            status=502,
            detail="The GitHub connector sync failed.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ConnectorSyncError):
        return _problem(
            code="connector_sync_failed",
            title="Connector sync failed",
            status=502,
            detail="The Google Drive connector sync failed.",
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, MissingProviderCredentialsError):
        return _problem(
            code="missing_provider_credentials",
            title="Missing provider credentials",
            status=500,
            detail=_MISSING_PROVIDER_CREDENTIALS_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ProfileNotFoundError):
        return _problem(
            code="workspace_ai_profile_not_found",
            title="Workspace AI profile not found",
            status=500,
            detail=_WORKSPACE_AI_PROFILE_NOT_FOUND_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ProfileActivationError):
        return _problem(
            code="workspace_ai_profile_invalid",
            title="Workspace AI profile invalid",
            status=500,
            detail=_WORKSPACE_AI_PROFILE_INVALID_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(
        exc,
        (
            ProfileCredentialError,
            CredentialInactiveError,
            CredentialNotFoundError,
        ),
    ):
        return _problem(
            code="missing_provider_credentials",
            title="Missing provider credentials",
            status=500,
            detail=_MISSING_PROVIDER_CREDENTIALS_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, (ProfileError, CredentialVaultError)):
        return _problem(
            code="workspace_ai_configuration_error",
            title="Workspace AI configuration error",
            status=500,
            detail=_CONFIGURATION_FAILURE_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ReindexRequired):
        return _problem(
            code="reindex_required",
            title="Reindex required",
            status=409,
            detail=(
                "Workspace documents must be re-indexed before retrieval "
                "because the embedding or chunking profile changed."
            ),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, VectorStoreOutOfSync):
        return _problem(
            code="vector_store_out_of_sync",
            title="Vector store out of sync",
            status=409,
            detail=(
                "Catalog READY status does not match workspace vectors for "
                "a requested source; re-sync or reindex that source."
            ),
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, (ConfigurationError, ConfigurationBoundaryError)):
        return _problem(
            code="configuration_error",
            title="Configuration error",
            status=500,
            detail=_CONFIGURATION_FAILURE_DETAIL,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ProviderAuthError):
        return _problem(
            code="provider_auth_failed",
            title="Provider authentication failed",
            status=502,
            detail=PROVIDER_AUTH_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ProviderCreditsError):
        return _problem(
            code="provider_credits_exhausted",
            title="Provider credits exhausted",
            status=502,
            detail=PROVIDER_CREDITS_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ProviderModelUnavailableError):
        return _problem(
            code="provider_model_unavailable",
            title="Provider model unavailable",
            status=502,
            detail=PROVIDER_MODEL_UNAVAILABLE_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ProviderRateLimitError):
        return _problem(
            code="provider_rate_limited",
            title="Provider rate limited",
            status=502,
            detail=PROVIDER_RATE_LIMIT_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ProviderTimeoutError):
        return _problem(
            code="provider_timeout",
            title="Provider timeout",
            status=502,
            detail=PROVIDER_TIMEOUT_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ProviderNetworkError):
        return _problem(
            code="provider_network_error",
            title="Provider network error",
            status=502,
            detail=PROVIDER_NETWORK_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, ProviderError):
        return _problem(
            code="provider_error",
            title="Provider error",
            status=502,
            detail=PROVIDER_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, (ToolRunFailedError, ToolFailureError)):
        return _problem(
            code="tool_failure",
            title="Tool failure",
            status=500,
            detail=TOOL_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(exc, VectorStoreError):
        return _problem(
            code="store_error",
            title="Store error",
            status=500,
            detail=OPERATIONAL_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    if isinstance(
        exc,
        (KnowledgeLoadError, DocumentUploadError, DocumentOperationError),
    ):
        return _problem(
            code="operational_error",
            title="Operational error",
            status=500,
            detail=OPERATIONAL_FAILURE_MESSAGE,
            instance=instance,
            request_id=request_id,
        )
    return _problem(
        code="internal_error",
        title="Internal error",
        status=500,
        detail=_INTERNAL_FAILURE_DETAIL,
        instance=instance,
        request_id=request_id,
    )


def problem_from_validation_errors(
    errors: list[ProblemError],
    *,
    instance: str | None = None,
    request_id: str | None = None,
) -> Problem:
    """Build a 422 Problem Details body for request/schema validation failures."""
    return _problem(
        code="validation_error",
        title=_VALIDATION_TITLE,
        status=422,
        detail="One or more fields are invalid.",
        instance=instance,
        request_id=request_id,
        errors=errors,
    )


def _problem(
    *,
    code: str,
    title: str,
    status: int,
    detail: str,
    instance: str | None,
    request_id: str | None,
    errors: list[ProblemError] | None = None,
    candidates: list[DuplicateContentCandidate] | None = None,
) -> Problem:
    return Problem(
        type=f"{_PROBLEM_BASE}/{code}",
        title=title,
        status=status,
        detail=detail,
        code=code,
        instance=instance,
        request_id=request_id,
        errors=errors,
        candidates=candidates,
    )
