"""Generic MCP side-effect approval in the shared registry (ADR 0010, #199)."""

from __future__ import annotations

import json
from collections.abc import Mapping

import pytest
from pydantic import BaseModel, ConfigDict

from composition.mcp.access import McpCallerContext
from composition.mcp.tool_registry import (
    APPROVAL_DECLINED_CODE,
    APPROVAL_REQUIRED_CODE,
    TOOL_UNAVAILABLE_CODE,
    VALIDATION_ERROR_CODE,
    McpToolContribution,
    McpToolRegistry,
)
from domain.errors import ToolTargetNotFoundError
from domain.tool_approval import (
    ApprovalDeferredError,
    ApprovalHints,
    PendingToolApproval,
    ToolApprovalPolicy,
)

SIDE_EFFECT = "fake.create_things"
READ_ONLY = "fake.read_things"
POLICY = ToolApprovalPolicy(require_approval=frozenset({SIDE_EFFECT}))


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thing_id: str


class _FakeTool:
    args_schema = _Args

    def __init__(self, name: str, *, hints_error: Exception | None = None) -> None:
        self.name = name
        self.description = "Fake tool"
        self.runs: list[Mapping[str, object]] = []
        self.hint_calls: list[Mapping[str, object]] = []
        self._hints_error = hints_error

    def approval_hints(self, arguments: Mapping[str, object]) -> ApprovalHints:
        self.hint_calls.append(dict(arguments))
        if self._hints_error is not None:
            raise self._hints_error
        return ApprovalHints(
            title="Create things",
            summary="Creates new things.",
            destination_label="QA",
            selected_title_count=3,
        )

    def run(self, arguments: Mapping[str, object]) -> str:
        self.runs.append(dict(arguments))
        return json.dumps({"ok": True})


class _UnhintedTool(_FakeTool):
    approval_hints = None  # type: ignore[assignment]


class _Gate:
    def __init__(self, answer: bool | Exception) -> None:
        self.answer = answer
        self.requests: list[PendingToolApproval] = []

    def __call__(self, request: PendingToolApproval) -> bool:
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _registry(tool: _FakeTool, policy: ToolApprovalPolicy = POLICY) -> McpToolRegistry:
    return McpToolRegistry(
        contributions=(McpToolContribution(tool.name, "fake-pack", lambda: tool),),
        enabled_packs=("fake-pack",),
        approval_policy=policy,
    )


def _caller(*tool_ids: str) -> McpCallerContext:
    return McpCallerContext("ws", "default", "prj_test", frozenset(tool_ids))


def test_side_effect_tool_without_a_gate_fails_closed() -> None:
    tool = _FakeTool(SIDE_EFFECT)

    result = _registry(tool).invoke_authorized(_caller(SIDE_EFFECT), SIDE_EFFECT, {"thing_id": "t"})

    assert result.is_error and result.code == APPROVAL_REQUIRED_CODE
    assert tool.runs == []


def test_system_admin_caller_still_requires_side_effect_approval() -> None:
    """#509: authorization ≠ HITL; active System Admin cannot skip MCP approval."""
    tool = _FakeTool(SIDE_EFFECT)
    admin_caller = McpCallerContext(
        "ws",
        "default",
        "prj_test",
        frozenset({SIDE_EFFECT}),
        user_id="usr_system_admin",
        can_write_project=True,
    )

    result = _registry(tool).invoke_authorized(
        admin_caller, SIDE_EFFECT, {"thing_id": "t"}
    )

    assert result.is_error and result.code == APPROVAL_REQUIRED_CODE
    assert tool.runs == []

    declined = _registry(tool).invoke_authorized(
        admin_caller, SIDE_EFFECT, {"thing_id": "t"}, approve=_Gate(False)
    )
    assert declined.is_error and declined.code == APPROVAL_DECLINED_CODE
    assert tool.runs == []


def test_declined_approval_never_runs_the_tool() -> None:
    tool = _FakeTool(SIDE_EFFECT)
    gate = _Gate(False)

    result = _registry(tool).invoke_authorized(
        _caller(SIDE_EFFECT), SIDE_EFFECT, {"thing_id": "secret-id"}, approve=gate
    )

    assert result.is_error and result.code == APPROVAL_DECLINED_CODE
    assert tool.runs == []
    [request] = gate.requests
    assert (request.tool_name, request.title, request.destination_label) == (
        SIDE_EFFECT,
        "Create things",
        "QA",
    )
    assert request.selected_title_count == 3
    assert "secret-id" not in repr(request)
    assert "secret-id" not in result.text


def test_approved_call_runs_the_tool_once() -> None:
    tool = _FakeTool(SIDE_EFFECT)

    result = _registry(tool).invoke_authorized(
        _caller(SIDE_EFFECT), SIDE_EFFECT, {"thing_id": "t"}, approve=_Gate(True)
    )

    assert not result.is_error
    assert tool.runs == [{"thing_id": "t"}]


def test_a_failing_gate_fails_closed() -> None:
    tool = _FakeTool(SIDE_EFFECT)

    result = _registry(tool).invoke_authorized(
        _caller(SIDE_EFFECT),
        SIDE_EFFECT,
        {"thing_id": "t"},
        approve=_Gate(RuntimeError("no back channel")),
    )

    assert result.code == APPROVAL_REQUIRED_CODE
    assert "back channel" not in result.text
    assert tool.runs == []


def test_a_failing_gate_logs_the_error_type_without_its_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO", logger="composition.mcp.tool_registry")

    _registry(_FakeTool(SIDE_EFFECT)).invoke_authorized(
        _caller(SIDE_EFFECT),
        SIDE_EFFECT,
        {"thing_id": "t"},
        approve=_Gate(TimeoutError("secret detail")),
    )

    assert "outcome=gate_unavailable error=TimeoutError" in caplog.text
    assert "secret detail" not in caplog.text


def test_a_deferred_approval_is_logged_as_input_required(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("INFO", logger="composition.mcp.tool_registry")
    tool = _FakeTool(SIDE_EFFECT)

    result = _registry(tool).invoke_authorized(
        _caller(SIDE_EFFECT),
        SIDE_EFFECT,
        {"thing_id": "t"},
        approve=_Gate(ApprovalDeferredError()),
    )

    assert result.code == APPROVAL_REQUIRED_CODE
    assert tool.runs == []
    assert "outcome=input_required" in caplog.text
    assert "gate_unavailable" not in caplog.text


def test_unauthorized_caller_is_unavailable_before_any_approval_work() -> None:
    tool = _FakeTool(SIDE_EFFECT)
    gate = _Gate(True)

    result = _registry(tool).invoke_authorized(
        _caller(), SIDE_EFFECT, {"thing_id": "t"}, approve=gate
    )

    assert result.code == TOOL_UNAVAILABLE_CODE
    assert (tool.hint_calls, gate.requests, tool.runs) == ([], [], [])


def test_invalid_arguments_fail_validation_before_the_gate() -> None:
    tool = _FakeTool(SIDE_EFFECT)
    gate = _Gate(True)

    result = _registry(tool).invoke_authorized(
        _caller(SIDE_EFFECT), SIDE_EFFECT, {"other": "x"}, approve=gate
    )

    assert result.code == VALIDATION_ERROR_CODE
    assert (tool.hint_calls, gate.requests, tool.runs) == ([], [], [])


def test_hint_failures_use_safe_codes_and_skip_the_gate() -> None:
    tool = _FakeTool(SIDE_EFFECT, hints_error=ToolTargetNotFoundError("missing"))
    gate = _Gate(True)

    result = _registry(tool).invoke_authorized(
        _caller(SIDE_EFFECT), SIDE_EFFECT, {"thing_id": "t"}, approve=gate
    )

    assert result.code == "not_found"
    assert (gate.requests, tool.runs) == ([], [])


def test_tools_without_hints_get_the_generic_projection() -> None:
    tool = _UnhintedTool(SIDE_EFFECT)
    gate = _Gate(False)

    _registry(tool).invoke_authorized(
        _caller(SIDE_EFFECT), SIDE_EFFECT, {"thing_id": "t"}, approve=gate
    )

    [request] = gate.requests
    assert request.title == "Approve tool action"


def test_read_only_tool_never_invokes_the_approval_projector_or_gate() -> None:
    tool = _FakeTool(READ_ONLY, hints_error=AssertionError("projector must not run"))
    gate = _Gate(AssertionError("gate must not run"))

    result = _registry(tool).invoke_authorized(
        _caller(READ_ONLY), READ_ONLY, {"thing_id": "t"}, approve=gate
    )

    assert not result.is_error
    assert tool.hint_calls == []
    assert gate.requests == []
    assert tool.runs == [{"thing_id": "t"}]


@pytest.mark.parametrize("approve", [None, _Gate(False)])
def test_read_only_tool_runs_with_or_without_a_gate(approve: _Gate | None) -> None:
    tool = _FakeTool(READ_ONLY)

    result = _registry(tool).invoke_authorized(
        _caller(READ_ONLY), READ_ONLY, {"thing_id": "t"}, approve=approve
    )

    assert not result.is_error


def test_mutating_tool_without_approval_still_requires_project_write() -> None:
    """Test Design-style mutators are not approval-gated but need project.write."""
    mutating = "software_delivery.test_design_confirm"
    tool = _FakeTool(mutating)
    registry = McpToolRegistry(
        contributions=(McpToolContribution(mutating, "fake-pack", lambda: tool),),
        enabled_packs=("fake-pack",),
        approval_policy=ToolApprovalPolicy(require_approval=frozenset()),
    )
    caller = McpCallerContext(
        "ws",
        "default",
        "prj_test",
        frozenset({mutating}),
        can_write_project=False,
    )

    result = registry.invoke_authorized(caller, mutating, {"thing_id": "t"})

    assert result.is_error
    assert result.code == TOOL_UNAVAILABLE_CODE
    assert tool.runs == []


def test_core_read_only_tool_runs_without_project_write() -> None:
    tool = _FakeTool("core.project_list")
    registry = McpToolRegistry(
        contributions=(
            McpToolContribution("core.project_list", None, lambda: tool),
        ),
        enabled_packs=(),
        approval_policy=ToolApprovalPolicy(require_approval=frozenset()),
    )
    caller = McpCallerContext(
        "ws",
        "default",
        "prj_test",
        frozenset({"core.project_list"}),
        can_write_project=False,
    )

    result = registry.invoke_authorized(caller, "core.project_list", {"thing_id": "t"})

    assert not result.is_error
    assert tool.runs == [{"thing_id": "t"}]


def test_registry_defaults_to_the_chat_approval_policy() -> None:
    tool = _FakeTool("software_delivery.create_xray_tests")
    registry = McpToolRegistry(
        contributions=(McpToolContribution(tool.name, "fake-pack", lambda: tool),),
        enabled_packs=("fake-pack",),
    )

    result = registry.invoke_authorized(_caller(tool.name), tool.name, {"thing_id": "t"})

    assert result.code == APPROVAL_REQUIRED_CODE
    assert tool.runs == []
