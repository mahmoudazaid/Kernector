"""Use case: discover work-item configuration for one context (#410).

Owns context dispatch, workspace + project authorization (before any provider
metadata call), owning-project resolution for existing work items, and failure
normalization. A failed discovery is never downgraded to an empty or
unsupported result: provider errors map to one of the taxonomy types in
``application.work_items.errors``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from application.errors import (
    ConfigurationError,
    JiraDataCenterCredentialsRejectedError,
    JiraReauthorizationRequiredError,
    SourceReauthorizationRequiredError,
)
from application.work_items.errors import (
    ConnectionFailedError,
    MissingConfigurationError,
    PermissionDeniedError,
    RateLimitedError,
    TemporarilyUnavailableError,
    WorkItemConfigurationError,
    WorkItemConfigurationInputError,
    WorkItemNotFoundError,
)
from application.work_items.models import (
    CreateConfiguration,
    CreateRequest,
    DiscoveryRequest,
    DiscoveryResult,
    EditConfiguration,
    EditRequest,
    ProjectConfiguration,
    ProjectRequest,
    TransitionConfiguration,
    TransitionRequest,
    WorkItemCaller,
)
from application.work_items.ports import (
    WorkItemAccessAuthorizer,
    WorkItemConfigurationDiscovery,
)
from domain.errors import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorNetworkError,
    ConnectorNotFoundError,
    ConnectorRateLimitError,
    ConnectorTimeoutError,
)

_T = TypeVar("_T")


class DiscoverWorkItemConfiguration:
    """Read-only configuration discovery bound to one trusted workspace.

    Args:
        workspace_id: Workspace the provider adapter is bound to. A caller from
            any other workspace is denied before any provider call.
        authorizer: Workspace membership and project authorization.
        discovery: Provider-agnostic discovery port for ``workspace_id``.
    """

    def __init__(
        self,
        *,
        workspace_id: str,
        authorizer: WorkItemAccessAuthorizer,
        discovery: WorkItemConfigurationDiscovery,
    ) -> None:
        self._workspace_id = workspace_id
        self._authorizer = authorizer
        self._discovery = discovery

    def execute(self, caller: WorkItemCaller, request: DiscoveryRequest) -> DiscoveryResult:
        """Authorize, then dispatch on ``request.context``.

        Raises:
            WorkItemConfigurationInputError: The request type is not a context.
            WorkItemConfigurationError: A taxonomy failure (permission, missing
                configuration, rate limit, connection, temporarily unavailable,
                unsupported, or not found).
        """
        if isinstance(request, ProjectRequest):
            return self.project(caller, request)
        if isinstance(request, CreateRequest):
            return self.create(caller, request)
        if isinstance(request, EditRequest):
            return self.edit(caller, request)
        if isinstance(request, TransitionRequest):
            return self.transition(caller, request)
        raise WorkItemConfigurationInputError("Unknown discovery context.")

    def project(self, caller: WorkItemCaller, request: ProjectRequest) -> ProjectConfiguration:
        self._authorize(caller, request.project)
        return self._provider(lambda: self._discovery.project_configuration(request.project))

    def create(self, caller: WorkItemCaller, request: CreateRequest) -> CreateConfiguration:
        self._authorize(caller, request.project)
        return self._provider(
            lambda: self._discovery.create_configuration(
                request.project, request.work_item_type, request.search
            )
        )

    def edit(self, caller: WorkItemCaller, request: EditRequest) -> EditConfiguration:
        project = self._owning_project(caller, request.work_item)
        return self._provider(
            lambda: self._discovery.edit_configuration(
                request.work_item, project, request.search
            )
        )

    def transition(
        self, caller: WorkItemCaller, request: TransitionRequest
    ) -> TransitionConfiguration:
        project = self._owning_project(caller, request.work_item)
        return self._provider(
            lambda: self._discovery.transition_configuration(request.work_item, project)
        )

    def _authorize(self, caller: WorkItemCaller, project: str | None) -> None:
        if not caller.workspace_id or caller.workspace_id != self._workspace_id:
            raise PermissionDeniedError()
        self._provider(lambda: self._authorizer.authorize_workspace(caller))
        if project is not None:
            self._provider(lambda: self._authorizer.authorize_project(caller, project))

    def _owning_project(self, caller: WorkItemCaller, work_item: str) -> str:
        """Resolve the owning project, then authorize it before metadata calls."""
        self._authorize(caller, None)
        project = self._provider(lambda: self._discovery.owning_project(work_item))
        self._authorize(caller, project)
        return project

    @staticmethod
    def _provider(operation: Callable[[], _T]) -> _T:
        try:
            return operation()
        except WorkItemConfigurationError:
            raise
        except Exception as error:
            normalized = normalize_failure(error)
            if normalized is None:
                raise
            raise normalized from None


def normalize_failure(error: BaseException) -> WorkItemConfigurationError | None:
    """Map a provider/composition failure to a taxonomy type, or ``None``.

    Order matters: rate limit, timeout, and network errors subclass
    ``ConnectorUnavailableError``.
    """
    if isinstance(error, WorkItemConfigurationError):
        return error
    if isinstance(
        error,
        (
            ConnectorAuthError,
            JiraReauthorizationRequiredError,
            JiraDataCenterCredentialsRejectedError,
            SourceReauthorizationRequiredError,
        ),
    ):
        return PermissionDeniedError()
    if isinstance(error, ConnectorNotFoundError):
        return WorkItemNotFoundError()
    if isinstance(error, ConnectorRateLimitError):
        retry_after = getattr(error, "retry_after_seconds", None)
        return RateLimitedError(
            retry_after_seconds=retry_after if isinstance(retry_after, int) else None
        )
    if isinstance(error, ConnectorTimeoutError | ConnectorNetworkError):
        return ConnectionFailedError()
    if isinstance(error, ConnectorError):
        return TemporarilyUnavailableError()
    if isinstance(error, ConfigurationError):
        return MissingConfigurationError()
    return None
