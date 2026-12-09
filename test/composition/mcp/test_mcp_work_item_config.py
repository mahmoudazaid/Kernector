"""MCP exposure and security of software_delivery.discover_work_item_configuration (#410)."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from application.work_items.discover import DiscoverWorkItemConfiguration
from application.work_items.errors import (
    ConnectionFailedError,
    MissingConfigurationError,
    PermissionDeniedError,
    RateLimitedError,
    TemporarilyUnavailableError,
    UnsupportedCapabilityError,
    WorkItemNotFoundError,
)
from application.work_items.models import (
    AssignableUser,
    ConfigurationField,
    CreateConfiguration,
    EditConfiguration,
    ProjectConfiguration,
    ProviderOption,
    Section,
    TransitionConfiguration,
    TransitionOption,
    WorkItemCaller,
)
from composition.mcp.access import McpCallerContext
from composition.mcp.tool_registry import (
    TOOL_UNAVAILABLE_CODE,
    VALIDATION_ERROR_CODE,
    McpToolContribution,
    McpToolRegistry,
    mcp_tool_name,
)
from composition.mcp.wiring import build_mcp_tool_registry
from composition.mcp.work_item_config import (
    DiscoverWorkItemConfigurationArgs,
    McpWorkItemConfigurationBinding,
    build_mcp_work_item_config_binding,
)
from infrastructure.config import DomainToolSettings, load_settings
from packs.software_delivery.registration import build_mcp_tools
from packs.software_delivery.tools.discover_work_item_configuration import (
    TOOL_NAME,
    DiscoverWorkItemConfigurationTool,
)

CALLER = McpCallerContext(
    "ws_a", "default", "prj_test", frozenset({TOOL_NAME}), user_id="usr_1"
)


class _Authorizer:
    def __init__(self) -> None:
        self.denied: set[str] = set()

    def authorize_workspace(self, caller: WorkItemCaller) -> None: ...

    def authorize_project(self, caller: WorkItemCaller, project: str) -> None:
        if project in self.denied:
            raise PermissionDeniedError()


class _Discovery:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.failure: Exception | None = None

    def _hit(self, *call: str) -> None:
        self.calls.append(call)
        if self.failure is not None:
            raise self.failure

    def owning_project(self, work_item: str) -> str:
        self._hit("owning_project", work_item)
        return "ENG"

    def project_configuration(self, project: str) -> ProjectConfiguration:
        self._hit("project", project)
        return ProjectConfiguration(
            project,
            Section.of((ProviderOption("10001", "Bug", "work_item_type"),)),
            Section.of(()),
            Section.unsupported(),
        )

    def create_configuration(self, project, work_item_type, search):  # noqa: ANN001
        self._hit("create", project, work_item_type, str(search))
        return CreateConfiguration(
            project,
            ProviderOption(work_item_type, "Bug", "work_item_type"),
            Section.of(
                (
                    ConfigurationField(
                        "summary",
                        "Summary",
                        "text",
                        required=True,
                        default=ProviderOption("d", "D", "allowed_value"),
                        allowed_values=None,
                    ),
                )
            ),
            Section.of((AssignableUser("u1", "Ada"),), truncated=True),
        )

    def edit_configuration(self, work_item, project, search):  # noqa: ANN001
        self._hit("edit", work_item, project)
        return EditConfiguration(work_item, project, Section.of(()), Section.of(()))

    def transition_configuration(self, work_item, project):  # noqa: ANN001
        self._hit("transition", work_item, project)
        return TransitionConfiguration(
            work_item,
            project,
            Section.of(
                (
                    TransitionOption(
                        "31",
                        "Done",
                        ProviderOption("3", "Done", "state"),
                        (ConfigurationField("resolution", "Resolution", "choice", True),),
                    ),
                )
            ),
        )


def _fixture() -> tuple[McpToolRegistry, _Discovery, _Authorizer, list[str]]:
    discovery, authorizer = _Discovery(), _Authorizer()
    workspaces: list[str] = []

    def factory(workspace_id: str) -> DiscoverWorkItemConfiguration:
        workspaces.append(workspace_id)
        return DiscoverWorkItemConfiguration(
            workspace_id=workspace_id, authorizer=authorizer, discovery=discovery
        )

    binding = McpWorkItemConfigurationBinding(factory)
    contributions = tuple(
        McpToolContribution(tool_id, "software-delivery", tool_factory)
        for tool_id, tool_factory in build_mcp_tools(work_item_config_binding=binding)
    )
    registry = McpToolRegistry(
        contributions=contributions, enabled_packs=("software-delivery",)
    )
    return registry, discovery, authorizer, workspaces


def test_exactly_one_tool_is_contributed_and_only_with_a_binding() -> None:
    assert build_mcp_tools() == ()

    [(tool_id, factory)] = build_mcp_tools(
        work_item_config_binding=McpWorkItemConfigurationBinding(lambda _w: None)  # type: ignore[arg-type,return-value]
    )

    assert tool_id == TOOL_NAME
    assert type(factory()) is DiscoverWorkItemConfigurationTool


def test_listing_is_allowlist_gated_and_strict() -> None:
    registry, *_ = _fixture()

    assert registry.list_effective(replace(CALLER, allowlist=frozenset())) == ()
    [descriptor] = registry.list_effective(CALLER)
    assert descriptor.name == mcp_tool_name(TOOL_NAME)
    schema = descriptor.input_schema
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["context"]
    assert set(schema["properties"]) == {
        "context",
        "project",
        "work_item_type",
        "work_item",
        "search",
    }
    assert schema["properties"]["context"]["enum"] == [
        "project",
        "create",
        "edit",
        "transition",
    ]
    assert "workspace_id" not in schema["properties"]


def test_every_context_runs_without_approval_and_matches_the_output_schema() -> None:
    registry, discovery, _, workspaces = _fixture()

    project = registry.invoke_authorized(
        CALLER, TOOL_NAME, {"context": "project", "project": "ENG"}, approve=None
    )
    create = registry.invoke_authorized(
        CALLER,
        TOOL_NAME,
        {"context": "create", "project": "ENG", "work_item_type": "10001", "search": "ada"},
    )
    edit = registry.invoke_authorized(
        CALLER, TOOL_NAME, {"context": "edit", "work_item": "ENG-1"}
    )
    transition = registry.invoke_authorized(
        CALLER, TOOL_NAME, {"context": "transition", "work_item": "ENG-1"}
    )

    for result in (project, create, edit, transition):
        assert result.is_error is False, result.text
    data = json.loads(project.text)
    assert data["context"] == "project"
    assert data["work_item_types"]["items"][0]["provider_key"] == "10001"
    assert data["components"] == {"supported": True, "truncated": False, "items": []}
    assert data["link_types"]["supported"] is False
    created = json.loads(create.text)
    assert created["assignable_users"]["truncated"] is True
    assert created["fields"]["items"][0]["default"]["provider_key"] == "d"
    assert json.loads(transition.text)["transitions"]["items"][0]["fields"][0]["required"]
    assert ("create", "ENG", "10001", "ada") in discovery.calls
    assert workspaces == ["ws_a"] * 4  # one workspace-bound use case per invocation


def test_read_only_callers_may_discover() -> None:
    registry, *_ = _fixture()

    result = registry.invoke_authorized(
        replace(CALLER, can_write_project=False),
        TOOL_NAME,
        {"context": "project", "project": "ENG"},
    )

    assert result.is_error is False


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"context": "nope"},
        {"context": "project"},
        {"context": "project", "project": "ENG", "search": "x"},
        {"context": "project", "project": "ENG", "work_item": "ENG-1"},
        {"context": "create", "project": "ENG"},
        {"context": "create", "work_item_type": "1"},
        {"context": "create", "project": "ENG", "work_item_type": "1", "work_item": "ENG-1"},
        {"context": "edit", "project": "ENG"},
        {"context": "edit", "work_item": "ENG-1", "work_item_type": "1"},
        {"context": "transition", "work_item": "ENG-1", "search": "x"},
        {"context": "transition"},
    ],
)
def test_context_specific_validation_rejects_before_any_provider_call(
    arguments: dict[str, object],
) -> None:
    registry, discovery, _, workspaces = _fixture()

    result = registry.invoke_authorized(CALLER, TOOL_NAME, arguments)

    assert result.code == VALIDATION_ERROR_CODE
    assert discovery.calls == []
    assert workspaces == []


@pytest.mark.parametrize(
    "override",
    [
        {"workspace_id": "ws_b"},
        {"workspace": "ws_b"},
        {"tenant_id": "ws_b"},
        {"profile_id": "other"},
    ],
)
def test_client_supplied_workspace_identifiers_are_rejected(
    override: dict[str, str],
) -> None:
    registry, discovery, _, workspaces = _fixture()

    result = registry.invoke_authorized(
        CALLER, TOOL_NAME, {"context": "project", "project": "ENG", **override}
    )

    assert result.code == VALIDATION_ERROR_CODE
    assert discovery.calls == [] and workspaces == []


def test_presented_project_id_must_match_the_caller_binding() -> None:
    registry, discovery, *_ = _fixture()

    result = registry.invoke_authorized(
        CALLER,
        TOOL_NAME,
        {"context": "project", "project": "ENG", "project_id": "prj_other"},
    )

    assert result.code == TOOL_UNAVAILABLE_CODE
    assert discovery.calls == []


def test_workspace_always_comes_from_the_authenticated_caller() -> None:
    registry, _, _, workspaces = _fixture()
    other = replace(CALLER, workspace_id="ws_z")

    registry.invoke_authorized(other, TOOL_NAME, {"context": "project", "project": "ENG"})

    assert workspaces == ["ws_z"]


def test_missing_user_identity_fails_closed_before_the_provider() -> None:
    registry, discovery, _, workspaces = _fixture()

    result = registry.invoke_authorized(
        replace(CALLER, user_id=""), TOOL_NAME, {"context": "project", "project": "ENG"}
    )

    assert result.code == TOOL_UNAVAILABLE_CODE
    assert discovery.calls == [] and workspaces == []


def test_pack_not_enabled_or_not_allowlisted_is_unavailable() -> None:
    registry, discovery, *_ = _fixture()
    disabled = McpToolRegistry(
        contributions=tuple(
            McpToolContribution(tool_id, "software-delivery", factory)
            for tool_id, factory in build_mcp_tools(
                work_item_config_binding=McpWorkItemConfigurationBinding(lambda w: None)  # type: ignore[arg-type,return-value]
            )
        ),
        enabled_packs=(),
    )
    args = {"context": "project", "project": "ENG"}

    assert disabled.list_effective(CALLER) == ()
    assert disabled.invoke_authorized(CALLER, TOOL_NAME, args).code == TOOL_UNAVAILABLE_CODE
    denied = registry.invoke_authorized(replace(CALLER, allowlist=frozenset()), TOOL_NAME, args)
    assert denied.code == TOOL_UNAVAILABLE_CODE
    assert discovery.calls == []


class _StubRetrieve:
    def execute(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return ()


@pytest.mark.parametrize(
    ("packs", "present"), [(("software-delivery",), True), ((), False)]
)
def test_deployment_pack_allowlist_controls_the_wired_registry(
    packs: tuple[str, ...], present: bool
) -> None:
    settings = replace(load_settings(), domain_tools=DomainToolSettings(enabled_packs=packs))

    registry = build_mcp_tool_registry(settings, retrieve=_StubRetrieve())  # type: ignore[arg-type]

    listed = {d.name for d in registry.list_effective(CALLER)}
    assert (mcp_tool_name(TOOL_NAME) in listed) is present


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (UnsupportedCapabilityError(), "unsupported_capability"),
        (MissingConfigurationError(), "missing_configuration"),
        (PermissionDeniedError(), "permission_denied"),
        (RateLimitedError(retry_after_seconds=3), "rate_limited"),
        (ConnectionFailedError(), "connection_failed"),
        (TemporarilyUnavailableError(), "temporarily_unavailable"),
        (WorkItemNotFoundError(), "not_found"),
    ],
)
def test_each_failure_category_has_a_distinct_safe_wire_code(
    failure: Exception, code: str
) -> None:
    registry, discovery, *_ = _fixture()
    discovery.failure = failure

    result = registry.invoke_authorized(
        CALLER, TOOL_NAME, {"context": "project", "project": "ENG"}
    )

    assert result.is_error and result.code == code
    assert set(result.structured or {}) == {"code", "message"}


def test_authorization_denial_is_permission_denied_and_skips_metadata() -> None:
    registry, discovery, authorizer, _ = _fixture()
    authorizer.denied.add("ENG")

    result = registry.invoke_authorized(
        CALLER, TOOL_NAME, {"context": "create", "project": "ENG", "work_item_type": "1"}
    )

    assert result.code == "permission_denied"
    assert discovery.calls == []


def test_provider_text_never_reaches_failures() -> None:
    from domain.errors import ConnectorAuthError

    registry, discovery, *_ = _fixture()
    discovery.failure = ConnectorAuthError("Bearer sk-secret https://jira.internal/x")

    result = registry.invoke_authorized(
        CALLER, TOOL_NAME, {"context": "project", "project": "ENG"}
    )

    assert "sk-secret" not in result.text and "jira.internal" not in result.text


def test_default_binding_builds_the_use_case_for_the_caller_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[object, str]] = []
    use_case = DiscoverWorkItemConfiguration(
        workspace_id="ws_a", authorizer=_Authorizer(), discovery=_Discovery()
    )

    def fake_build(settings, workspace_id, **_kwargs):  # noqa: ANN001
        seen.append((settings, workspace_id))
        return use_case

    monkeypatch.setattr(
        "composition.jira.work_item_config.build_work_item_config_discovery", fake_build
    )
    settings = load_settings()
    binding = build_mcp_work_item_config_binding(settings)

    out = _with_caller(
        lambda: binding.workflow().discover({"context": "project", "project": "ENG"})
    )

    assert out["project"] == "ENG"
    assert seen == [(settings, "ws_a")]


def _with_caller(fn):  # noqa: ANN001, ANN202
    from composition.mcp.access import bind_caller

    with bind_caller(CALLER):
        return fn()


def test_args_schema_rejects_unknown_context_with_a_safe_message() -> None:
    with pytest.raises(Exception):
        DiscoverWorkItemConfigurationArgs.model_validate({"context": "delete"})
