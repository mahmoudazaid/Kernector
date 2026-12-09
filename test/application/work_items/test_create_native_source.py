"""NativeCreateMetadataSource delegates to #410 discovery (#648)."""

from __future__ import annotations

from typing import Any

import pytest

from application.work_items.create_native_source import NativeCreateMetadataSource
from application.work_items.errors import (
    PermissionDeniedError,
    RateLimitedError,
    TemporarilyUnavailableError,
    WorkItemNotFoundError,
)
from application.work_items.models import (
    AssignableUser,
    ConfigurationField,
    CreateConfiguration,
    CreateRequest,
    ProjectConfiguration,
    ProjectRequest,
    ProviderOption,
    Section,
    WorkItemCaller,
)


class _FakeDiscover:
    def __init__(
        self,
        *,
        project: ProjectConfiguration | None = None,
        create: CreateConfiguration | None = None,
        error: Exception | None = None,
        fail_on: str | None = None,
    ) -> None:
        self.project_result = project
        self.create_result = create
        self.error = error
        self.fail_on = fail_on
        self.calls: list[str] = []

    def project(self, caller: WorkItemCaller, request: ProjectRequest) -> ProjectConfiguration:
        self.calls.append("project")
        if self.error is not None and self.fail_on in {None, "project"}:
            raise self.error
        assert self.project_result is not None
        return self.project_result

    def create(self, caller: WorkItemCaller, request: CreateRequest) -> CreateConfiguration:
        self.calls.append("create")
        if self.error is not None and self.fail_on in {None, "create"}:
            raise self.error
        assert self.create_result is not None
        return self.create_result


def _configs() -> tuple[ProjectConfiguration, CreateConfiguration]:
    project = ProjectConfiguration(
        project="ENG",
        work_item_types=Section.of(
            (ProviderOption("10001", "Bug", "work_item_type"),)
        ),
        components=Section.of((ProviderOption("1", "API", "component"),)),
        link_types=Section.of((ProviderOption("1", "Blocks", "link_type"),)),
    )
    create = CreateConfiguration(
        project="ENG",
        work_item_type=ProviderOption("10001", "Bug", "work_item_type"),
        fields=Section.of(
            (
                ConfigurationField(
                    provider_key="summary",
                    display_name="Summary",
                    kind="text",
                    required=True,
                    provider_metadata={"allowed_values_truncated": True},
                ),
            )
        ),
        assignable_users=Section.of(
            (AssignableUser("u1", "Ada"),), truncated=True
        ),
    )
    return project, create


def test_native_source_maps_successful_discovery() -> None:
    project, create = _configs()
    source = NativeCreateMetadataSource(
        provider_kind="jira", discovery=_FakeDiscover(project=project, create=create)  # type: ignore[arg-type]
    )
    meta = source.get(
        WorkItemCaller("ws", "usr"), CreateRequest(project="ENG", work_item_type="10001")
    )
    assert meta.provenance == "native_discovery"
    assert meta.fields.items[0].allowed_values_truncated is True
    assert meta.assignable_users.truncated is True


@pytest.mark.parametrize(
    "error",
    [
        PermissionDeniedError(),
        RateLimitedError(),
        TemporarilyUnavailableError(),
        WorkItemNotFoundError(),
    ],
)
def test_native_source_propagates_discovery_errors_unchanged(error: Exception) -> None:
    source = NativeCreateMetadataSource(
        provider_kind="jira",
        discovery=_FakeDiscover(error=error, fail_on="project"),  # type: ignore[arg-type]
    )
    with pytest.raises(type(error)) as caught:
        source.get(
            WorkItemCaller("ws", "usr"),
            CreateRequest(project="ENG", work_item_type="10001"),
        )
    assert caught.value is error
