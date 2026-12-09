"""Error → tool taxonomy mapping for #410 discovery and #648 create."""

from __future__ import annotations

import inspect

import pytest

from application.work_items import errors as work_item_errors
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
from application.work_items.tool_errors import to_tool_failure
from composition.mcp import work_item_config as mcp_work_item_config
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

_CASES: tuple[tuple[type[WorkItemConfigurationError | WorkItemCreateError], type], ...] = (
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


def _concrete_subclasses(base: type) -> set[type]:
    return {
        obj
        for _, obj in inspect.getmembers(work_item_errors, inspect.isclass)
        if issubclass(obj, base) and obj is not base and obj.__module__ == work_item_errors.__name__
    }


@pytest.mark.parametrize(("application_type", "tool_type"), _CASES)
def test_to_tool_failure_maps_each_error(
    application_type: type[WorkItemConfigurationError | WorkItemCreateError],
    tool_type: type,
) -> None:
    mapped = to_tool_failure(application_type())
    assert type(mapped) is tool_type
    assert type(mapped) is not ToolFailureError


def test_every_concrete_configuration_and_create_subclass_is_mapped() -> None:
    expected = _concrete_subclasses(WorkItemConfigurationError) | _concrete_subclasses(
        WorkItemCreateError
    )
    # InputRejectedError sibling is not a WorkItemConfigurationError subclass for tools.
    covered = {application_type for application_type, _ in _CASES}
    assert covered == expected


def test_mcp_tool_failure_delegates_to_shared_map() -> None:
    source = inspect.getsource(mcp_work_item_config._tool_failure)
    assert "to_tool_failure" in source
    assert "_FAILURES" not in inspect.getsource(mcp_work_item_config)


@pytest.mark.parametrize("application_type", [row[0] for row in _CASES])
def test_create_and_discovery_messages_are_fixed_and_secret_free(
    application_type: type[WorkItemConfigurationError | WorkItemCreateError],
) -> None:
    err = application_type()
    text = str(err)
    assert text == application_type.message
    lowered = text.lower()
    for leak in ("sk-", "bearer ", "token=", "passwd", "apikey", "authorization"):
        assert leak not in lowered
