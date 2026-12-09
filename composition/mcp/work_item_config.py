"""Composition adapter: work-item configuration discovery MCP binding (#410).

Owns the strict argument/result schemas, trusted caller + workspace
resolution, and the mapping from the application taxonomy to MCP-safe tool
failures. The workspace always comes from the authenticated MCP caller; any
client-supplied ``workspace_id`` (or other unknown argument) is rejected by the
strict schema before any provider call.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from pydantic_core import PydanticCustomError

from application.work_items.discover import DiscoverWorkItemConfiguration
from application.work_items.errors import (
    ConnectionFailedError,
    MissingConfigurationError,
    PermissionDeniedError,
    RateLimitedError,
    TemporarilyUnavailableError,
    UnsupportedCapabilityError,
    WorkItemConfigurationError,
    WorkItemConfigurationInputError,
    WorkItemNotFoundError,
)
from application.work_items.models import (
    AssignableUser,
    ConfigurationField,
    CreateConfiguration,
    CreateRequest,
    DiscoveryRequest,
    EditConfiguration,
    EditRequest,
    ProjectConfiguration,
    ProjectRequest,
    ProviderOption,
    Section,
    TransitionConfiguration,
    TransitionOption,
    TransitionRequest,
    WorkItemCaller,
)
from composition.mcp.tool_registry import SAFE_VALIDATION_ERROR_TYPE
from domain.errors import (
    ToolArgumentValidationError,
    ToolConnectionFailedError,
    ToolFailureError,
    ToolMissingConfigurationError,
    ToolPermissionDeniedError,
    ToolRateLimitedError,
    ToolTargetNotFoundError,
    ToolTemporarilyUnavailableError,
    ToolUnavailableError,
    ToolUnsupportedCapabilityError,
)
from infrastructure.config import Settings

Reference = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]
SearchText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)]

_REQUIRED: Mapping[str, frozenset[str]] = {
    "project": frozenset({"project"}),
    "create": frozenset({"project", "work_item_type"}),
    "edit": frozenset({"work_item"}),
    "transition": frozenset({"work_item"}),
}
_ALLOWED: Mapping[str, frozenset[str]] = {
    "project": frozenset({"project"}),
    "create": frozenset({"project", "work_item_type", "search"}),
    "edit": frozenset({"work_item", "search"}),
    "transition": frozenset({"work_item"}),
}
_CONTEXT_MESSAGE: Mapping[str, str] = {
    "project": "context project requires project and accepts no other inputs.",
    "create": (
        "context create requires project and work_item_type and accepts an "
        "optional search."
    ),
    "edit": "context edit requires work_item and accepts an optional search.",
    "transition": "context transition requires work_item and accepts no other inputs.",
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DiscoverWorkItemConfigurationArgs(_Strict):
    """Arguments for ``software_delivery.discover_work_item_configuration``."""

    context: Literal["project", "create", "edit", "transition"] = Field(
        description=(
            "What to discover: project, create, edit, or transition. Each "
            "context accepts only its own inputs."
        )
    )
    project: Reference | None = Field(
        default=None,
        description="Provider project reference (project and create contexts).",
    )
    work_item_type: Reference | None = Field(
        default=None,
        description=(
            "Work item type provider_key or name from the project context "
            "(create context)."
        ),
    )
    work_item: Reference | None = Field(
        default=None,
        description="Existing work item key (edit and transition contexts).",
    )
    search: SearchText | None = Field(
        default=None,
        description="Narrows assignable users (create and edit contexts).",
    )

    @model_validator(mode="after")
    def _context_inputs(self) -> DiscoverWorkItemConfigurationArgs:
        supplied = {
            name
            for name in ("project", "work_item_type", "work_item", "search")
            if getattr(self, name) not in (None, "")
        }
        if not _REQUIRED[self.context] <= supplied or not supplied <= _ALLOWED[self.context]:
            raise PydanticCustomError(
                SAFE_VALIDATION_ERROR_TYPE, _CONTEXT_MESSAGE[self.context]
            )
        return self


class ProviderOptionOut(_Strict):
    provider_key: str
    display_name: str
    kind: str
    supported_operations: list[str]
    provider_metadata: dict[str, str | int | float | bool | None]


class FieldOut(_Strict):
    provider_key: str
    display_name: str
    kind: str
    required: bool
    has_default: bool
    default: (
        ProviderOptionOut
        | list[ProviderOptionOut]
        | str
        | int
        | float
        | bool
        | None
    )
    supported_operations: list[str]
    allowed_values: list[ProviderOptionOut] | None
    allowed_values_mode: Literal["inline", "search_required", "none"]
    custom: bool
    provider_metadata: dict[str, str | int | float | bool | None]


class UserOut(_Strict):
    provider_key: str
    display_name: str
    active: bool


class TransitionOut(_Strict):
    provider_key: str
    display_name: str
    target_state: ProviderOptionOut | None
    fields: list[FieldOut]
    provider_metadata: dict[str, str | int | float | bool | None]


class OptionSection(_Strict):
    supported: bool
    truncated: bool
    items: list[ProviderOptionOut]


class FieldSection(_Strict):
    supported: bool
    truncated: bool
    items: list[FieldOut]


class UserSection(_Strict):
    supported: bool
    truncated: bool
    items: list[UserOut]


class TransitionSection(_Strict):
    supported: bool
    truncated: bool
    items: list[TransitionOut]


class WorkItemConfigurationResult(_Strict):
    """One discovery answer; only the sections of the asked context are set."""

    context: Literal["project", "create", "edit", "transition"]
    project: str
    work_item: str | None = None
    work_item_type: ProviderOptionOut | None = None
    work_item_types: OptionSection | None = None
    components: OptionSection | None = None
    link_types: OptionSection | None = None
    fields: FieldSection | None = None
    assignable_users: UserSection | None = None
    transitions: TransitionSection | None = None
    untrusted_provider_text: bool = True


UseCaseFactory = Callable[[str], DiscoverWorkItemConfiguration]

_FAILURES: tuple[tuple[type[WorkItemConfigurationError], type[ToolFailureError]], ...] = (
    (UnsupportedCapabilityError, ToolUnsupportedCapabilityError),
    (MissingConfigurationError, ToolMissingConfigurationError),
    (PermissionDeniedError, ToolPermissionDeniedError),
    (RateLimitedError, ToolRateLimitedError),
    (ConnectionFailedError, ToolConnectionFailedError),
    (TemporarilyUnavailableError, ToolTemporarilyUnavailableError),
    (WorkItemNotFoundError, ToolTargetNotFoundError),
)


class McpWorkItemConfigurationWorkflow:
    """Caller-bound discovery for one MCP invocation."""

    def __init__(self, use_case_factory: UseCaseFactory) -> None:
        self._use_case_factory = use_case_factory

    def discover(self, arguments: Mapping[str, object]) -> Mapping[str, object]:
        from composition.mcp.access import current_caller

        try:
            args = DiscoverWorkItemConfigurationArgs.model_validate(dict(arguments))
            request = _request(args)
        except (WorkItemConfigurationInputError, ValueError) as error:
            raise ToolArgumentValidationError(
                "Invalid discover_work_item_configuration arguments"
            ) from error
        caller = current_caller()
        if caller is None or not caller.user_id:
            raise ToolUnavailableError("authenticated caller required")
        use_case = self._use_case_factory(caller.workspace_id)
        try:
            result = use_case.execute(
                WorkItemCaller(workspace_id=caller.workspace_id, user_id=caller.user_id),
                request,
            )
        except WorkItemConfigurationError as error:
            raise _tool_failure(error) from None
        return _project(result).model_dump(mode="json")


class McpWorkItemConfigurationBinding:
    """Binding contributed to the pack's ``build_mcp_tools``."""

    args: type = DiscoverWorkItemConfigurationArgs
    result: type = WorkItemConfigurationResult

    def __init__(self, use_case_factory: UseCaseFactory) -> None:
        self._use_case_factory = use_case_factory

    def workflow(self) -> McpWorkItemConfigurationWorkflow:
        return McpWorkItemConfigurationWorkflow(self._use_case_factory)


def build_mcp_work_item_config_binding(
    settings: Settings,
    *,
    use_case_factory: UseCaseFactory | None = None,
) -> McpWorkItemConfigurationBinding:
    """Return a binding that builds the workspace-bound use case per invocation."""

    def _default(workspace_id: str) -> DiscoverWorkItemConfiguration:
        from composition.jira.work_item_config import build_work_item_config_discovery

        return build_work_item_config_discovery(settings, workspace_id)

    return McpWorkItemConfigurationBinding(use_case_factory or _default)


def _request(args: DiscoverWorkItemConfigurationArgs) -> DiscoveryRequest:
    if args.context == "project":
        return ProjectRequest(project=str(args.project))
    if args.context == "create":
        return CreateRequest(
            project=str(args.project),
            work_item_type=str(args.work_item_type),
            search=args.search,
        )
    if args.context == "edit":
        return EditRequest(work_item=str(args.work_item), search=args.search)
    return TransitionRequest(work_item=str(args.work_item))


def _tool_failure(error: WorkItemConfigurationError) -> ToolFailureError:
    for application_type, tool_type in _FAILURES:
        if isinstance(error, application_type):
            return tool_type()
    return ToolFailureError()


def _project(
    result: ProjectConfiguration
    | CreateConfiguration
    | EditConfiguration
    | TransitionConfiguration,
) -> WorkItemConfigurationResult:
    if isinstance(result, ProjectConfiguration):
        return WorkItemConfigurationResult(
            context="project",
            project=result.project,
            work_item_types=_options(result.work_item_types),
            components=_options(result.components),
            link_types=_options(result.link_types),
        )
    if isinstance(result, CreateConfiguration):
        return WorkItemConfigurationResult(
            context="create",
            project=result.project,
            work_item_type=_option(result.work_item_type),
            fields=_fields(result.fields),
            assignable_users=_users(result.assignable_users),
        )
    if isinstance(result, EditConfiguration):
        return WorkItemConfigurationResult(
            context="edit",
            project=result.project,
            work_item=result.work_item,
            fields=_fields(result.fields),
            assignable_users=_users(result.assignable_users),
        )
    return WorkItemConfigurationResult(
        context="transition",
        project=result.project,
        work_item=result.work_item,
        transitions=TransitionSection(
            supported=result.transitions.supported,
            truncated=result.transitions.truncated,
            items=[_transition(t) for t in result.transitions.items],
        ),
    )


def _option(option: ProviderOption) -> ProviderOptionOut:
    return ProviderOptionOut(
        provider_key=option.provider_key,
        display_name=option.display_name,
        kind=option.kind,
        supported_operations=list(option.supported_operations),
        provider_metadata=dict(option.provider_metadata),
    )


def _options(section: Section[ProviderOption]) -> OptionSection:
    return OptionSection(
        supported=section.supported,
        truncated=section.truncated,
        items=[_option(o) for o in section.items],
    )


def _field(field: ConfigurationField) -> FieldOut:
    default = field.default
    if isinstance(default, ProviderOption):
        mapped_default: (
            ProviderOptionOut | list[ProviderOptionOut] | str | int | float | bool | None
        ) = _option(default)
    elif isinstance(default, tuple):
        mapped_default = [_option(entry) for entry in default]
    else:
        mapped_default = default
    return FieldOut(
        provider_key=field.provider_key,
        display_name=field.display_name,
        kind=field.kind,
        required=field.required,
        has_default=field.has_default,
        default=mapped_default,
        supported_operations=list(field.supported_operations),
        allowed_values=(
            None
            if field.allowed_values is None
            else [_option(o) for o in field.allowed_values]
        ),
        allowed_values_mode=field.allowed_values_mode,
        custom=field.custom,
        provider_metadata=dict(field.provider_metadata),
    )


def _fields(section: Section[ConfigurationField]) -> FieldSection:
    return FieldSection(
        supported=section.supported,
        truncated=section.truncated,
        items=[_field(f) for f in section.items],
    )


def _users(section: Section[AssignableUser]) -> UserSection:
    return UserSection(
        supported=section.supported,
        truncated=section.truncated,
        items=[
            UserOut(provider_key=u.provider_key, display_name=u.display_name, active=u.active)
            for u in section.items
        ],
    )


def _transition(transition: TransitionOption) -> TransitionOut:
    return TransitionOut(
        provider_key=transition.provider_key,
        display_name=transition.display_name,
        target_state=(
            None if transition.target_state is None else _option(transition.target_state)
        ),
        fields=[_field(f) for f in transition.fields],
        provider_metadata=dict(transition.provider_metadata),
    )
