"""Native CreateMetadata source over real #410 discovery (Cloud + DC, #648)."""

from __future__ import annotations

import pytest

from application.work_items.create_native_source import NativeCreateMetadataSource
from application.work_items.errors import (
    ConnectionFailedError,
    MissingConfigurationError,
    PermissionDeniedError,
    RateLimitedError,
    TemporarilyUnavailableError,
    WorkItemNotFoundError,
)
from application.work_items.models import CreateRequest
from domain.errors import (
    ConnectorNetworkError,
    ConnectorTimeoutError,
    ConnectorUnavailableError,
)
from infrastructure.connectors.jira.errors import JiraRateLimitError
from test.composition.work_item_config_contract.harness import WS_C


def _source(harness, workspace_id: str = "ws_a") -> NativeCreateMetadataSource:  # noqa: ANN001
    return NativeCreateMetadataSource(
        provider_kind="jira",
        discovery=harness.use_case(workspace_id),
    )


def _create_request(**kwargs: object) -> CreateRequest:
    return CreateRequest(
        **{"project": "ENG", "work_item_type": "10001", **kwargs}  # type: ignore[arg-type]
    )


def test_native_source_maps_create_metadata_for_edition(harness) -> None:  # noqa: ANN001
    meta = _source(harness).get(harness.caller(), _create_request())

    assert meta.provenance == "native_discovery"
    assert meta.provider_kind == "jira"
    assert meta.project == "ENG"
    assert meta.work_item_type == "10001"
    assert meta.work_item_types.supported is True
    assert {t.provider_key for t in meta.work_item_types.items} >= {"10001", "10002"}
    fields = {f.provider_key: f for f in meta.fields.items}
    assert fields["summary"].required is True
    assert fields["assignee"].is_assignee is True
    assert fields["reporter"].is_assignee is False
    assert fields["priority"].allowed_values_mode == "inline"
    assert fields["customfield_10200"].allowed_values_mode == "search_required"
    assert meta.assignable_users.supported is True
    assert meta.components.supported is True
    assert meta.link_types.supported is True
    assert meta.relationships_supported is True


def test_native_source_preserves_assignable_users_truncation(harness) -> None:  # noqa: ANN001
    harness.jira_a.users["ENG"] = [
        {"accountId": f"a{i}", "name": f"u{i}", "displayName": f"User {i}"}
        for i in range(500)
    ]

    meta = _source(harness).get(harness.caller(), _create_request())

    assert len(meta.assignable_users.items) == 200
    assert meta.assignable_users.truncated is True


@pytest.mark.parametrize("broken", ["empty_non_terminal", "endless"])
def test_incomplete_pages_surface_as_temporarily_unavailable(
    harness, broken: str
) -> None:  # noqa: ANN001
    harness.jira_a.broken = broken  # type: ignore[assignment]

    with pytest.raises(TemporarilyUnavailableError):
        _source(harness).get(harness.caller(), _create_request())


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (JiraRateLimitError(30), RateLimitedError),
        (ConnectorNetworkError("down"), ConnectionFailedError),
        (ConnectorTimeoutError("slow"), ConnectionFailedError),
        (ConnectorUnavailableError("HTTP 503"), TemporarilyUnavailableError),
    ],
)
def test_transport_failures_surface_unchanged(harness, failure, expected) -> None:  # noqa: ANN001
    harness.jira_a.fail("", failure)

    with pytest.raises(expected) as raised:
        _source(harness).get(harness.caller(), _create_request())
    assert type(raised.value) is expected


def test_rejected_credentials_surface_as_permission_denied(harness) -> None:  # noqa: ANN001
    harness.reject_auth()

    with pytest.raises(PermissionDeniedError):
        _source(harness).get(harness.caller(), _create_request())


def test_disconnected_workspace_surfaces_as_missing_configuration(harness) -> None:  # noqa: ANN001
    harness.disconnect()

    with pytest.raises(MissingConfigurationError):
        _source(harness).get(harness.caller(), _create_request())
    assert harness.jira_a.calls == []


def test_workspace_without_edition_surfaces_as_missing_configuration(
    harness,
) -> None:  # noqa: ANN001
    with pytest.raises(MissingConfigurationError):
        _source(harness, WS_C).get(harness.caller(WS_C), _create_request())


def test_unknown_project_surfaces_as_not_found(harness) -> None:  # noqa: ANN001
    harness.jira_a.projects.pop("ENG")

    with pytest.raises(WorkItemNotFoundError):
        _source(harness).get(harness.caller(), _create_request())


def test_project_outside_selection_surfaces_as_permission_denied(harness) -> None:  # noqa: ANN001
    with pytest.raises(PermissionDeniedError):
        _source(harness).get(
            harness.caller(), CreateRequest(project="SEC", work_item_type="1")
        )
    assert harness.jira_a.calls == []


def test_unknown_work_item_type_surfaces_as_not_found(harness) -> None:  # noqa: ANN001
    with pytest.raises(WorkItemNotFoundError):
        _source(harness).get(
            harness.caller(),
            CreateRequest(project="ENG", work_item_type="does-not-exist"),
        )
