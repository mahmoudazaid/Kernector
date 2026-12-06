"""Jira Data Center issues as a Test Design source (Hub vault credentials).

Every failure leaving the reader is a freshly built provider-neutral error with
no cause or context, so Jira diagnostics (response bodies, URLs) never reach
responses or logged tracebacks. Auth uses the workspace Hub credential store
only — never ``JIRA_DC_TOKEN`` or the env JSON state file. Fetches go through
``with_hub_bearer`` so expired OAuth access tokens refresh instead of wiping
the refresh token via ``authenticated_hub_call``.
"""

from __future__ import annotations

from collections.abc import Callable

from application.errors import (
    InsufficientEvidenceError,
    JiraDataCenterCredentialsRejectedError,
    JiraReauthorizationRequiredError,
    SourceItemNotFoundError,
    SourceNotConnectedError,
    SourceReauthorizationRequiredError,
)
from composition.jira.data_center_hub import (
    WorkspaceBoundJiraDataCenterCredentialStore,
    with_hub_bearer,
)
from composition.test_design.errors import TestDesignValidationError
from composition.test_design.sources import AmbiguousSourceLocatorError
from domain.errors import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorNetworkError,
    ConnectorNotFoundError,
    ConnectorRateLimitError,
    ConnectorTimeoutError,
    ConnectorUnavailableError,
)
from domain.knowledge import SourceDocument, SourceLocator
from domain.ports import LiveSourceReader
from infrastructure.config import Settings
from infrastructure.connectors.jira.issue_locator import (
    AmbiguousJiraIssueLocatorError,
    InvalidJiraIssueLocatorError,
    JiraBrowseBase,
    canonicalize_jira_issue_locator,
    extract_jira_issue_locator,
)
from infrastructure.connectors.jira.issue_source_reader import (
    JiraDataCenterIssueClient,
    JiraDataCenterIssueSourceReader,
    JiraIssueEmptyEvidenceError,
    JiraIssuePayloadError,
)

_INVALID_LOCATOR = "source_locator.locator must be a Jira issue key or browse URL"
_INVALID_REQUEST = "The test-design request was invalid."
_NO_EVIDENCE = "No usable grounded evidence for test coverage planning."
_NOT_FOUND = "The source item was not found."
_NOT_CONNECTED = "The source is not connected."
_REJECTED = "The source authorization was rejected. Connect again."
_TRANSPORT_ERRORS: tuple[tuple[type[ConnectorError], str], ...] = (
    (ConnectorRateLimitError, "The source rate limit was exceeded."),
    (ConnectorTimeoutError, "The source request timed out."),
    (ConnectorNetworkError, "The source network request failed."),
    (ConnectorUnavailableError, "The source is temporarily unavailable."),
)
_REQUEST_FAILED = "The source request failed."


class JiraDataCenterTestDesignSource:
    """``TestDesignSource`` over a single live Jira Data Center issue.

    ``canonicalize`` is pure parsing over the workspace Data Center base URL.
    Readiness (Hub vault credential present) is checked by ``reader``.
    """

    provider = "jira"

    def __init__(
        self,
        *,
        settings: Settings,
        base_url: str,
        credential_store_provider: Callable[
            [], WorkspaceBoundJiraDataCenterCredentialStore
        ],
        client_factory: Callable[[str, str], JiraDataCenterIssueClient],
        project_keys_provider: Callable[[], tuple[str, ...]] | None = None,
        acceptance_criteria_field: str | None = None,
        oauth_gateway=None,
    ) -> None:
        self._settings = settings
        self._base_url = base_url
        self._credential_store_provider = credential_store_provider
        self._client_factory = client_factory
        self._project_keys_provider = project_keys_provider
        self._acceptance_criteria_field = acceptance_criteria_field
        self._oauth_gateway = oauth_gateway
        self._browse_base = JiraBrowseBase.parse(base_url)

    def canonicalize(self, locator: str) -> str:
        try:
            return canonicalize_jira_issue_locator(locator, base=self._browse_base)
        except InvalidJiraIssueLocatorError as error:
            raise TestDesignValidationError(_INVALID_LOCATOR) from error

    def extract_locator(self, text: str) -> str | None:
        keys: list[str] = []
        seen: set[str] = set()
        if self._project_keys_provider is not None:
            for key in self._project_keys_provider():
                if key not in seen:
                    seen.add(key)
                    keys.append(key)
        try:
            return extract_jira_issue_locator(
                text,
                base=self._browse_base,
                project_keys=tuple(keys),
            )
        except AmbiguousJiraIssueLocatorError as error:
            raise AmbiguousSourceLocatorError(str(error)) from error

    def reader(self) -> LiveSourceReader:
        store = self._credential_store_provider()
        try:
            view = store.load()
        except JiraReauthorizationRequiredError as error:
            raise SourceReauthorizationRequiredError(_REJECTED) from error
        if view is None:
            raise SourceNotConnectedError(_NOT_CONNECTED)
        if view.reauthorization_required:
            raise SourceReauthorizationRequiredError(_REJECTED)
        if not view.has_secret:
            raise SourceNotConnectedError(_NOT_CONNECTED)
        return _HubNeutralIssueReader(
            settings=self._settings,
            store=store,
            client_factory=self._client_factory,
            acceptance_criteria_field=self._acceptance_criteria_field,
            oauth_gateway=self._oauth_gateway,
        )


def build_jira_data_center_test_design_source(
    *,
    settings: Settings,
    base_url: str,
    credential_store_provider: Callable[[], WorkspaceBoundJiraDataCenterCredentialStore],
    client_factory: Callable[[str, str], JiraDataCenterIssueClient] | None = None,
    project_keys_provider: Callable[[], tuple[str, ...]] | None = None,
    acceptance_criteria_field: str | None = None,
    oauth_gateway=None,
) -> JiraDataCenterTestDesignSource:
    """Build the source over the Hub vault credential and HTTP issue client."""

    def http_client(url: str, token: str) -> JiraDataCenterIssueClient:
        from infrastructure.connectors.jira.data_center import HttpJiraDataCenterClient

        return HttpJiraDataCenterClient(url, token)

    return JiraDataCenterTestDesignSource(
        settings=settings,
        base_url=base_url,
        credential_store_provider=credential_store_provider,
        client_factory=client_factory if client_factory is not None else http_client,
        project_keys_provider=project_keys_provider,
        acceptance_criteria_field=acceptance_criteria_field,
        oauth_gateway=oauth_gateway,
    )


class _HubNeutralIssueReader:
    """Fetch via Hub vault bearer; translate every Jira failure to a neutral error."""

    def __init__(
        self,
        *,
        settings: Settings,
        store: WorkspaceBoundJiraDataCenterCredentialStore,
        client_factory: Callable[[str, str], JiraDataCenterIssueClient],
        acceptance_criteria_field: str | None,
        oauth_gateway=None,
    ) -> None:
        self._settings = settings
        self._store = store
        self._client_factory = client_factory
        self._acceptance_criteria_field = acceptance_criteria_field
        self._oauth_gateway = oauth_gateway

    def fetch(self, locator: SourceLocator) -> SourceDocument:
        try:
            return with_hub_bearer(
                self._store,
                settings=self._settings,
                client_factory=self._client_factory,
                oauth_gateway=self._oauth_gateway,
                operation=lambda client: JiraDataCenterIssueSourceReader(
                    client,
                    acceptance_criteria_field=self._acceptance_criteria_field,
                ).fetch(locator),
            )
        except JiraDataCenterCredentialsRejectedError:
            failure: Exception = SourceReauthorizationRequiredError(_REJECTED)
        except JiraReauthorizationRequiredError:
            failure = SourceReauthorizationRequiredError(_REJECTED)
        except SourceNotConnectedError as error:
            failure = SourceNotConnectedError(str(error) or _NOT_CONNECTED)
        except JiraIssueEmptyEvidenceError:
            failure = InsufficientEvidenceError(_NO_EVIDENCE)
        except JiraIssuePayloadError:
            failure = TestDesignValidationError(_INVALID_REQUEST)
        except ConnectorNotFoundError:
            failure = SourceItemNotFoundError(_NOT_FOUND)
        except ConnectorError as error:
            failure = _neutral_connector_error(error)
        # Raised outside the handler so the Jira error is not kept as __context__.
        raise failure from None


def _neutral_connector_error(error: ConnectorError) -> Exception:
    if isinstance(error, ConnectorAuthError):
        return SourceReauthorizationRequiredError(_REJECTED)
    for error_type, message in _TRANSPORT_ERRORS:
        if isinstance(error, error_type):
            return error_type(message)
    return ConnectorError(_REQUEST_FAILED)
