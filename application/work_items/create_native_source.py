"""Native CreateMetadata source over #410 discovery (#648).

Adds no provider I/O of its own: every WorkItemConfigurationError from
DiscoverWorkItemConfiguration propagates unchanged.
"""

from __future__ import annotations

from application.work_items.create_metadata import map_native_create_metadata
from application.work_items.create_models import CreateMetadata
from application.work_items.discover import DiscoverWorkItemConfiguration
from application.work_items.models import (
    CreateRequest,
    ProjectRequest,
    WorkItemCaller,
)


class NativeCreateMetadataSource:
    """``WorkItemCreateMetadataSource`` backed by #410 project + create discovery."""

    def __init__(
        self,
        *,
        provider_kind: str,
        discovery: DiscoverWorkItemConfiguration,
    ) -> None:
        self._provider_kind = provider_kind
        self._discovery = discovery

    def get(self, caller: WorkItemCaller, request: CreateRequest) -> CreateMetadata:
        project = self._discovery.project(caller, ProjectRequest(project=request.project))
        create = self._discovery.create(caller, request)
        return map_native_create_metadata(self._provider_kind, project, create)
