"""MCP tool ``software_delivery.discover_work_item_configuration`` (#410).

Read-only: describes what the workspace's connected tracker accepts for a
project, a work item to create, a work item to edit, or a work item to
transition. The pack owns the tool id and description; composition owns the
strict schemas, trusted workspace/caller resolution, authorization and the
provider-neutral projection, so the tool never sees a workspace id. Needs no
approval.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Protocol

TOOL_NAME = "software_delivery.discover_work_item_configuration"

JsonObject = Mapping[str, object]


class WorkItemConfigurationWorkflow(Protocol):
    """Caller- and workspace-bound discovery supplied by composition."""

    def discover(self, arguments: JsonObject) -> JsonObject: ...


class WorkItemConfigurationMcpBinding(Protocol):
    """Composition-owned schemas plus a per-invocation workflow factory."""

    @property
    def args(self) -> type: ...

    @property
    def result(self) -> type: ...

    def workflow(self) -> WorkItemConfigurationWorkflow: ...


class DiscoverWorkItemConfigurationTool:
    """Implements ``domain.ports.Tool``; read-only, never gated by approval."""

    _description = (
        "Discover the work item configuration of the workspace's connected "
        "tracker. Required context selects the question: project (work item "
        "types, components, link types), create (fields, required values, "
        "allowed values and project-scoped assignable users for one work item "
        "type), edit (editable fields and assignable users for one existing "
        "work item), transition (available transitions and their fields for "
        "one existing work item). Optional search narrows assignable users. "
        "Provider identifiers are opaque provider_key values. Read-only; the "
        "workspace is always the caller's and cannot be supplied."
    )

    def __init__(self, binding: WorkItemConfigurationMcpBinding) -> None:
        self._binding = binding
        self.args_schema: type | None = binding.args
        self.output_schema: type | None = binding.result

    @property
    def name(self) -> str:
        return TOOL_NAME

    @property
    def description(self) -> str:
        return self._description

    def run(self, arguments: Mapping[str, object]) -> str:
        result = self._binding.workflow().discover(dict(arguments))
        return json.dumps(dict(result), separators=(",", ":"))


DISCOVER_WORK_ITEM_CONFIGURATION_MCP_TOOLS: Sequence[tuple[str, type]] = (
    (TOOL_NAME, DiscoverWorkItemConfigurationTool),
)
