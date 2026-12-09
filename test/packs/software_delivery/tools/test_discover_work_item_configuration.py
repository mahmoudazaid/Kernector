"""Pack tool for software_delivery.discover_work_item_configuration (#410)."""

from __future__ import annotations

import json
from collections.abc import Mapping

from packs.software_delivery.tools.discover_work_item_configuration import (
    DISCOVER_WORK_ITEM_CONFIGURATION_MCP_TOOLS,
    TOOL_NAME,
    DiscoverWorkItemConfigurationTool,
)


class _Args:
    pass


class _Result:
    pass


class _Workflow:
    def __init__(self) -> None:
        self.seen: list[Mapping[str, object]] = []

    def discover(self, arguments: Mapping[str, object]) -> Mapping[str, object]:
        self.seen.append(arguments)
        return {"context": arguments["context"], "project": "ENG"}


class _Binding:
    args = _Args
    result = _Result

    def __init__(self) -> None:
        self.workflow_obj = _Workflow()

    def workflow(self) -> _Workflow:
        return self.workflow_obj


def test_one_read_only_tool_with_a_stable_id() -> None:
    assert DISCOVER_WORK_ITEM_CONFIGURATION_MCP_TOOLS == (
        (TOOL_NAME, DiscoverWorkItemConfigurationTool),
    )
    assert TOOL_NAME == "software_delivery.discover_work_item_configuration"


def test_tool_exposes_binding_schemas_and_never_an_approval_hint() -> None:
    tool = DiscoverWorkItemConfigurationTool(_Binding())  # type: ignore[arg-type]

    assert tool.name == TOOL_NAME
    assert tool.args_schema is _Args and tool.output_schema is _Result
    assert not hasattr(tool, "approval_hints")
    for context in ("project", "create", "edit", "transition"):
        assert context in tool.description
    assert "cannot be supplied" in tool.description


def test_run_delegates_to_the_binding_and_returns_compact_json() -> None:
    binding = _Binding()
    tool = DiscoverWorkItemConfigurationTool(binding)  # type: ignore[arg-type]

    out = tool.run({"context": "project", "project": "ENG"})

    assert out == '{"context":"project","project":"ENG"}'
    assert json.loads(out)["project"] == "ENG"
    assert binding.workflow_obj.seen == [{"context": "project", "project": "ENG"}]
