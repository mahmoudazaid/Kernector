"""Public problem_from_exception taxonomy mapping."""

import pytest

from application.contracts import AskRequest
from application.errors import (
    ApplicationValidationError,
    ConfigurationError,
    GitHubNotConnectedError,
    GitHubReauthorizationRequiredError,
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
    JiraInsecureBaseUrlError,
    JiraNotConnectedError,
    JiraReauthorizationRequiredError,
    JiraSelectionRequiredError,
    JiraSetupRequiredError,
    JiraSiteSelectionRequiredError,
    JiraTokenRejectedError,
    MissingProviderCredentialsError,
    SourceItemNotFoundError,
    SourceNotConnectedError,
    SourceReauthorizationRequiredError,
    UploadTooLargeError,
)
from application.input_safety import UNSAFE_QUERY_MESSAGE
from composition.errors import (
    ConnectorSyncError,
    DocumentContentError,
    DocumentOperationError,
    DocumentUploadError,
    GitHubConnectorError,
    JiraConnectorError,
    JiraConnectorSyncError,
    JiraIssueLimitExceededError,
    JiraRequestRateLimitedError,
    JiraRequestTimeoutError,
    JiraUnexpectedResponseError,
    JiraUnavailableError,
    JiraUnreachableError,
    KnowledgeLoadError,
    PartialDocumentOperationError,
    UnknownUploadedDocumentError,
)
from composition.software_delivery.chat import ToolRunFailedError
from domain.errors import (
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
from domain.providers.errors import (
    CredentialInactiveError,
    ProfileActivationError,
    ProfileCredentialError,
    ProfileNotFoundError,
)
from domain.models import Message
from presentation.failure_messages import (
    OPERATIONAL_FAILURE_MESSAGE,
    PROVIDER_AUTH_FAILURE_MESSAGE,
    PROVIDER_CREDITS_FAILURE_MESSAGE,
    PROVIDER_MODEL_UNAVAILABLE_FAILURE_MESSAGE,
    PROVIDER_NETWORK_FAILURE_MESSAGE,
    PROVIDER_RATE_LIMIT_FAILURE_MESSAGE,
    PROVIDER_TIMEOUT_FAILURE_MESSAGE,
    TOOL_FAILURE_MESSAGE,
)
from presentation.http.errors import (
    DOCUMENT_NOT_FOUND_DETAIL,
    DOCUMENT_PARTIAL_DETAILS,
    DOCUMENT_UNREADABLE_DETAIL,
    MISSING_UPLOAD_FILE_DETAIL,
    MissingUploadFileError,
    UnsupportedDocumentTypeError,
    problem_from_exception,
    problem_responses,
)


@pytest.mark.parametrize(
    ("exc", "status", "code"),
    [
        (ApplicationValidationError("bad field"), 500, "operational_error"),
        (DomainValidationError("invariant"), 500, "operational_error"),
        (InsufficientEvidenceError("no hits"), 422, "insufficient_evidence"),
        (ConfigurationError("missing key"), 500, "configuration_error"),
        (
            MissingProviderCredentialsError(
                "Missing OPENROUTER_API_KEY. Add it to .env before chatting."
            ),
            500,
            "missing_provider_credentials",
        ),
        (ProfileNotFoundError("profile not found"), 500, "workspace_ai_profile_not_found"),
        (
            ProfileActivationError("profile is not active"),
            500,
            "workspace_ai_profile_invalid",
        ),
        (
            ProfileCredentialError("credential is not active"),
            500,
            "missing_provider_credentials",
        ),
        (
            CredentialInactiveError("credential is not active"),
            500,
            "missing_provider_credentials",
        ),
        (
            GoogleDriveNotConfiguredError("missing folder"),
            409,
            "google_drive_unconfigured",
        ),
        (
            GoogleDriveOAuthNotConfiguredError("missing client"),
            409,
            "google_drive_oauth_unconfigured",
        ),
        (
            GoogleDriveNotConnectedError("no grant"),
            409,
            "google_drive_not_connected",
        ),
        (
            GoogleDriveReauthorizationRequiredError("revoked"),
            409,
            "google_drive_reauthorization_required",
        ),
        (ConnectorSyncError("vendor body"), 502, "connector_sync_failed"),
        (GitHubConnectorError("vendor body"), 502, "github_request_failed"),
        (GitHubNotConnectedError("no grant"), 409, "github_not_connected"),
        (SourceNotConnectedError("no grant"), 409, "source_not_connected"),
        (
            GitHubReauthorizationRequiredError("revoked"),
            409,
            "github_reauthorization_required",
        ),
        (
            SourceReauthorizationRequiredError("rejected"),
            409,
            "source_reauthorization_required",
        ),
        (SourceItemNotFoundError("missing"), 404, "connector_not_found"),
        (JiraNotConnectedError("no grant"), 409, "jira_not_connected"),
        (
            JiraSiteSelectionRequiredError("no site"),
            409,
            "jira_site_selection_required",
        ),
        (JiraSelectionRequiredError("no projects"), 409, "jira_selection_required"),
        (
            JiraReauthorizationRequiredError("revoked"),
            409,
            "jira_reauthorization_required",
        ),
        (JiraDataCenterModeError("dc"), 409, "jira_data_center_mode"),
        (
            JiraInsecureBaseUrlError("http blocked"),
            409,
            "jira_insecure_base_url",
        ),
        (JiraSetupRequiredError("no url"), 409, "jira_setup_required"),
        (
            JiraDataCenterCredentialsRejectedError("rejected"),
            409,
            "jira_reauthorization_required",
        ),
        (JiraConnectorError("vendor body"), 502, "jira_request_failed"),
        (JiraConnectorSyncError("vendor body"), 502, "connector_sync_failed"),
        (JiraIssueLimitExceededError("too many"), 502, "jira_issue_limit_exceeded"),
        (ProviderError("upstream"), 502, "provider_error"),
        (ToolFailureError("tool broke"), 500, "tool_failure"),
        (
            ToolRunFailedError("A tool failed during the run."),
            500,
            "tool_failure",
        ),
        (VectorStoreError("chroma down"), 500, "store_error"),
        (KnowledgeLoadError("corpus"), 500, "operational_error"),
        (RuntimeError("mystery"), 500, "internal_error"),
    ],
)
def test_problem_from_exception_maps_taxonomy(
    exc: BaseException, status: int, code: str
) -> None:
    problem = problem_from_exception(exc)

    assert problem.status == status
    assert problem.code == code
    assert problem.type == f"https://kernector.dev/problems/{code}"
    assert "Traceback" not in problem.detail
    assert "Traceback" not in problem.title


def test_provider_error_uses_fixed_sanitized_detail() -> None:
    problem = problem_from_exception(ProviderError("sk-secret-token"))

    assert problem.detail == "The model provider could not complete the request."
    assert "sk-secret" not in problem.detail


@pytest.mark.parametrize(
    ("exc", "status", "code", "detail"),
    [
        (
            ConnectorAuthError("vendor body"),
            502,
            "connector_auth_failed",
            "The connector rejected the credentials or permissions.",
        ),
        (
            ConnectorNotFoundError("vendor body"),
            404,
            "connector_not_found",
            "The requested connector resource was not found.",
        ),
        (
            ConnectorRateLimitError("vendor body"),
            502,
            "connector_rate_limited",
            "The connector rate limit was exceeded.",
        ),
        (
            ConnectorTimeoutError("vendor body"),
            502,
            "connector_timeout",
            "The connector request timed out.",
        ),
        (
            ConnectorNetworkError("vendor body"),
            502,
            "connector_network_error",
            "The connector network request failed.",
        ),
        (
            ConnectorUnavailableError("vendor body"),
            502,
            "connector_unavailable",
            "The connector is temporarily unavailable.",
        ),
        (
            ConnectorError("vendor body"),
            502,
            "connector_request_failed",
            "The connector request failed.",
        ),
        (
            GitHubConnectorError("vendor body"),
            502,
            "github_request_failed",
            "The GitHub request failed.",
        ),
    ],
)
def test_shared_connector_problem_details_stay_provider_agnostic(
    exc: BaseException, status: int, code: str, detail: str
) -> None:
    """Pin shared connector_* copy so Jira-specific mapping cannot change it (#669)."""
    problem = problem_from_exception(exc)

    assert problem.status == status
    assert problem.code == code
    assert problem.detail == detail
    assert "vendor body" not in problem.detail
    assert problem.type == f"https://kernector.dev/problems/{code}"


@pytest.mark.parametrize(
    ("exc", "status", "code", "detail_contains"),
    [
        (
            JiraRequestRateLimitedError("x", retry_after_seconds=17),
            502,
            "jira_request_failed",
            "Try again in 17 seconds.",
        ),
        (
            JiraRequestRateLimitedError("x", retry_after_seconds=1),
            502,
            "jira_request_failed",
            "Try again in 1 second.",
        ),
        (
            JiraRequestRateLimitedError("x", retry_after_seconds=60),
            502,
            "jira_request_failed",
            "Try again in 1 minute.",
        ),
        (
            JiraRequestRateLimitedError("x", retry_after_seconds=90),
            502,
            "jira_request_failed",
            "Try again in 1 minute 30 seconds.",
        ),
        (
            JiraRequestRateLimitedError("x", retry_after_seconds=3661),
            502,
            "jira_request_failed",
            "Try again in 1 hour 1 minute 1 second.",
        ),
        (
            JiraRequestRateLimitedError("x", retry_after_seconds=90061),
            502,
            "jira_request_failed",
            "Try again in 1 day 1 hour 1 minute 1 second.",
        ),
        (
            JiraRequestRateLimitedError("x", retry_after_seconds=2 * 24 * 3600 + 3 * 3600),
            502,
            "jira_request_failed",
            "Try again in 2 days 3 hours.",
        ),
        (
            # INT64_MAX / garbage Retry-After must not surface as e+17 minutes.
            JiraRequestRateLimitedError("x", retry_after_seconds=2**63 - 1),
            502,
            "jira_request_failed",
            "Wait a few minutes, then try again.",
        ),
        (
            JiraRequestRateLimitedError("x", retry_after_seconds=None),
            502,
            "jira_request_failed",
            "Wait a few minutes, then try again.",
        ),
        (
            JiraRequestRateLimitedError("x", retry_after_seconds=0),
            502,
            "jira_request_failed",
            "Wait a few minutes, then try again.",
        ),
        (
            JiraRequestTimeoutError("x"),
            502,
            "jira_request_failed",
            "Jira took too long to respond. Try again.",
        ),
        (
            JiraUnreachableError("x"),
            502,
            "jira_request_failed",
            "Kernector can't reach Jira.",
        ),
        (
            JiraUnavailableError("x"),
            502,
            "jira_request_failed",
            "Jira is temporarily unavailable. Try again later.",
        ),
        (
            JiraUnexpectedResponseError("x"),
            502,
            "jira_request_failed",
            "Jira returned a web page instead of API data.",
        ),
        (
            JiraConnectorError("vendor body"),
            502,
            "jira_request_failed",
            "The Jira request failed.",
        ),
        (
            JiraBaseUrlInvalidError("x"),
            409,
            "jira_base_url_invalid",
            "No Jira API was found at this URL.",
        ),
        (
            JiraTokenRejectedError("x"),
            409,
            "jira_reauthorization_required",
            "Jira rejected this token.",
        ),
        (
            JiraDataCenterCredentialsRejectedError("rejected"),
            409,
            "jira_reauthorization_required",
            "Jira Data Center rejected the Hub credential. Reconnect from the Hub.",
        ),
    ],
)
def test_jira_connect_failure_problem_details(
    exc: BaseException, status: int, code: str, detail_contains: str
) -> None:
    problem = problem_from_exception(exc)

    assert problem.status == status
    assert problem.code == code
    assert detail_contains in problem.detail
    assert "vendor body" not in problem.detail
    assert problem.type == f"https://kernector.dev/problems/{code}"


@pytest.mark.parametrize(
    ("exc", "code", "detail"),
    [
        (ProviderAuthError("sk-secret"), "provider_auth_failed", PROVIDER_AUTH_FAILURE_MESSAGE),
        (
            ProviderCreditsError("sk-secret"),
            "provider_credits_exhausted",
            PROVIDER_CREDITS_FAILURE_MESSAGE,
        ),
        (
            ProviderModelUnavailableError("sk-secret"),
            "provider_model_unavailable",
            PROVIDER_MODEL_UNAVAILABLE_FAILURE_MESSAGE,
        ),
        (
            ProviderRateLimitError("sk-secret"),
            "provider_rate_limited",
            PROVIDER_RATE_LIMIT_FAILURE_MESSAGE,
        ),
        (ProviderTimeoutError("sk-secret"), "provider_timeout", PROVIDER_TIMEOUT_FAILURE_MESSAGE),
        (
            ProviderNetworkError("sk-secret"),
            "provider_network_error",
            PROVIDER_NETWORK_FAILURE_MESSAGE,
        ),
    ],
)
def test_actionable_provider_errors_map_to_curated_details(
    exc: ProviderError, code: str, detail: str
) -> None:
    problem = problem_from_exception(exc)

    assert problem.status == 502
    assert problem.code == code
    assert problem.detail == detail
    assert "sk-secret" not in problem.detail
    assert problem.type == f"https://kernector.dev/problems/{code}"


def test_tool_failure_uses_fixed_sanitized_detail() -> None:
    problem = problem_from_exception(ToolFailureError("vendor body"))

    assert problem.detail == "A tool failed while processing your request."


def test_operational_errors_use_fixed_sanitized_detail() -> None:
    problem = problem_from_exception(VectorStoreError("internal path /var/chroma"))

    assert problem.detail == "Something went wrong while processing your request."
    assert "/var/chroma" not in problem.detail


def test_application_validation_does_not_leak_exception_text() -> None:
    problem = problem_from_exception(
        ApplicationValidationError("Query must not be blank.")
    )

    assert problem.status == 500
    assert problem.code == "operational_error"
    assert problem.detail == OPERATIONAL_FAILURE_MESSAGE
    assert "Query must not be blank" not in problem.detail


def test_input_rejected_maps_to_422_invalid_query_with_boundary_message() -> None:
    problem = problem_from_exception(InputRejectedError(UNSAFE_QUERY_MESSAGE))

    assert problem.status == 422
    assert problem.code == "invalid_query"
    assert problem.detail == UNSAFE_QUERY_MESSAGE
    assert problem.type == "https://kernector.dev/problems/invalid_query"


def test_plain_application_validation_still_maps_to_500() -> None:
    problem = problem_from_exception(ApplicationValidationError("bad field"))

    assert problem.status == 500
    assert problem.code == "operational_error"
    assert problem.detail == OPERATIONAL_FAILURE_MESSAGE


def test_domain_validation_from_message_invariant_does_not_leak_content() -> None:
    with pytest.raises(DomainValidationError) as caught:
        Message(role="bogus", content="secret-corpus-text")

    problem = problem_from_exception(caught.value)
    body = problem.model_dump_json()

    assert problem.status == 500
    assert problem.code == "operational_error"
    assert problem.detail == OPERATIONAL_FAILURE_MESSAGE
    assert "secret-corpus-text" not in body
    assert "bogus" not in body


def test_application_validation_from_ask_history_does_not_leak_turn_text() -> None:
    sensitive = "secret-user-turn-text"
    with pytest.raises(ApplicationValidationError) as caught:
        AskRequest(query="ok", history=[sensitive])  # type: ignore[list-item]

    problem = problem_from_exception(caught.value)
    body = problem.model_dump_json()

    assert problem.status == 500
    assert problem.code == "operational_error"
    assert problem.detail == OPERATIONAL_FAILURE_MESSAGE
    assert sensitive not in body


def test_unknown_uploaded_document_maps_to_404() -> None:
    problem = problem_from_exception(
        UnknownUploadedDocumentError("missing source id-xyz")
    )

    assert problem.status == 404
    assert problem.code == "document_not_found"
    assert problem.detail == DOCUMENT_NOT_FOUND_DETAIL
    assert "id-xyz" not in problem.detail


def test_plain_document_operation_error_still_maps_to_500() -> None:
    problem = problem_from_exception(
        DocumentOperationError("catalog path /var/secret/uploads.json")
    )

    assert problem.status == 500
    assert problem.code == "operational_error"
    assert problem.detail == OPERATIONAL_FAILURE_MESSAGE
    assert "/var/secret" not in problem.detail


def test_document_content_error_maps_to_422_unreadable() -> None:
    problem = problem_from_exception(
        DocumentContentError("/tmp/scan.pdf: no extractable text")
    )

    assert problem.status == 422
    assert problem.code == "document_unreadable"
    assert problem.detail == DOCUMENT_UNREADABLE_DETAIL
    assert "/tmp/scan.pdf" not in problem.detail


def test_document_upload_error_still_maps_to_500() -> None:
    problem = problem_from_exception(DocumentUploadError("extractor blew up"))

    assert problem.status == 500
    assert problem.code == "operational_error"
    assert problem.detail == OPERATIONAL_FAILURE_MESSAGE


@pytest.mark.parametrize(
    ("operation", "detail"),
    [
        ("create", DOCUMENT_PARTIAL_DETAILS["create"]),
        (
            "update_document_version",
            DOCUMENT_PARTIAL_DETAILS["update_document_version"],
        ),
        ("delete", DOCUMENT_PARTIAL_DETAILS["delete"]),
    ],
)
def test_partial_document_operation_maps_to_409(
    operation: str, detail: str
) -> None:
    problem = problem_from_exception(
        PartialDocumentOperationError(
            "adapter leaked /var/chroma",
            operation=operation,  # type: ignore[arg-type]
        )
    )

    assert problem.status == 409
    assert problem.code == "document_partial_failure"
    assert problem.detail == detail
    assert "/var/chroma" not in problem.detail


def test_upload_too_large_maps_to_413() -> None:
    problem = problem_from_exception(
        UploadTooLargeError.for_file(
            limit_bytes=5_242_880, actual_bytes=5_242_881
        )
    )

    assert problem.status == 413
    assert problem.code == "upload_too_large"
    assert problem.title == "Upload too large"
    assert problem.detail == (
        "Upload must be at most 5242880 bytes; this file is 5242881 bytes."
    )


def test_upload_too_large_without_actual_bytes_uses_limit_only_sentence() -> None:
    problem = problem_from_exception(
        UploadTooLargeError.for_request(limit_bytes=100)
    )

    assert problem.status == 413
    assert problem.code == "upload_too_large"
    assert problem.detail == "Upload must be at most 100 bytes."


def test_upload_too_large_detail_names_limit_without_caller_repr() -> None:
    problem = problem_from_exception(
        UploadTooLargeError.for_file(limit_bytes=16, actual_bytes=17)
    )
    body = problem.model_dump_json()

    assert problem.detail == (
        "Upload must be at most 16 bytes; this file is 17 bytes."
    )
    assert "UploadPayload(" not in body


def test_configuration_boundary_error_maps_like_configuration_error() -> None:
    from domain.errors import ConfigurationBoundaryError

    problem = problem_from_exception(
        ConfigurationBoundaryError("adapter config missing")
    )
    assert problem.status == 500
    assert problem.code == "configuration_error"
    assert problem.detail == "The service is not configured correctly."
    assert "adapter config" not in problem.detail


def test_google_drive_unconfigured_is_not_swallowed_by_configuration_error() -> None:
    """Subclass must map to 409; ConfigurationError remains 500."""
    unconfigured = problem_from_exception(
        GoogleDriveNotConfiguredError("GOOGLE_DRIVE_FOLDER_ID missing")
    )
    generic = problem_from_exception(ConfigurationError("missing key"))

    assert isinstance(
        GoogleDriveNotConfiguredError("missing"), ConfigurationError
    )
    assert unconfigured.status == 409
    assert unconfigured.code == "google_drive_unconfigured"
    assert "GOOGLE_DRIVE_FOLDER_ID" not in unconfigured.detail
    assert generic.status == 500
    assert generic.code == "configuration_error"


def test_missing_provider_credentials_uses_fixed_safe_detail() -> None:
    message = "Missing OPENROUTER_API_KEY. Add it to .env before chatting."
    problem = problem_from_exception(MissingProviderCredentialsError(message))
    assert problem.code == "missing_provider_credentials"
    assert problem.detail == (
        "Required LLM provider credentials are missing. Check server configuration."
    )
    assert problem.status == 500
    assert "OPENROUTER_API_KEY" not in problem.detail
    assert ".env" not in problem.detail


def test_workspace_ai_profile_errors_use_typed_sanitized_details() -> None:
    missing = problem_from_exception(ProfileNotFoundError("profile not found /secret"))
    invalid = problem_from_exception(
        ProfileActivationError("capability mismatch sk-secret")
    )
    credential = problem_from_exception(
        ProfileCredentialError("credential is not active vault://x")
    )

    assert missing.code == "workspace_ai_profile_not_found"
    assert missing.status == 500
    assert "/secret" not in missing.detail
    assert invalid.code == "workspace_ai_profile_invalid"
    assert "sk-secret" not in invalid.detail
    assert credential.code == "missing_provider_credentials"
    assert "vault://" not in credential.detail


def test_google_drive_oauth_errors_are_not_swallowed_by_configuration_error() -> None:
    oauth = problem_from_exception(
        GoogleDriveOAuthNotConfiguredError("GOOGLE_OAUTH_CLIENT_SECRET missing")
    )
    disconnected = problem_from_exception(GoogleDriveNotConnectedError("no grant"))
    reauth = problem_from_exception(
        GoogleDriveReauthorizationRequiredError("token 1//revoked")
    )

    assert oauth.status == 409
    assert oauth.code == "google_drive_oauth_unconfigured"
    assert "CLIENT_SECRET" not in oauth.detail
    assert disconnected.status == 409
    assert disconnected.code == "google_drive_not_connected"
    assert reauth.status == 409
    assert reauth.code == "google_drive_reauthorization_required"
    assert "1//" not in reauth.detail
    selection = problem_from_exception(
        GoogleDriveSelectionRequiredError("Google Drive sync scope is not selected")
    )
    assert selection.status == 409
    assert selection.code == "google_drive_selection_required"


def test_connector_sync_error_uses_fixed_sanitized_detail() -> None:
    problem = problem_from_exception(ConnectorSyncError("path /secret/sa.json"))

    assert problem.status == 502
    assert problem.code == "connector_sync_failed"
    assert problem.detail == "The Google Drive connector sync failed."
    assert "/secret/sa.json" not in problem.detail


def test_github_connector_error_uses_fixed_sanitized_detail() -> None:
    problem = problem_from_exception(GitHubConnectorError("vendor body /secret/token"))

    assert problem.status == 502
    assert problem.code == "github_request_failed"
    assert problem.detail == "The GitHub request failed."
    assert "/secret/token" not in problem.detail


def test_problem_responses_413_describes_payload_too_large() -> None:
    responses = problem_responses(413)

    assert responses[413]["description"] == "Payload too large"


def test_unsupported_document_type_maps_to_422() -> None:
    detail = (
        "unsupported document type ('.docx'); supported types are "
        ".markdown, .md, .pdf, .txt"
    )
    problem = problem_from_exception(UnsupportedDocumentTypeError(detail))

    assert problem.status == 422
    assert problem.code == "unsupported_document_type"
    assert problem.detail == detail


def test_missing_upload_file_maps_to_422_with_upload_missing_copy() -> None:
    problem = problem_from_exception(MissingUploadFileError())

    assert problem.status == 422
    assert problem.code == "missing_upload_file"
    assert problem.detail == MISSING_UPLOAD_FILE_DETAIL


def test_partial_document_unknown_operation_uses_fallback_detail() -> None:
    exc = PartialDocumentOperationError("half", operation="create")
    exc.operation = "unexpected"  # type: ignore[assignment]

    problem = problem_from_exception(exc)

    assert problem.status == 409
    assert problem.code == "document_partial_failure"
    assert "retry" in problem.detail.lower()
    assert problem.detail not in DOCUMENT_PARTIAL_DETAILS.values()
