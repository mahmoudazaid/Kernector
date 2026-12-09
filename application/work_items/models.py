"""Provider-neutral work-item configuration contract (#410).

Providers (Jira Cloud/Data Center today; Azure DevOps later) describe their
configuration through these wrappers. Provider identifiers are opaque
``provider_key`` strings; anything else provider-specific lives in the bounded
``provider_metadata`` bag, never as first-class contract fields.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, Generic, Literal, TypeVar

from application.work_items.errors import WorkItemConfigurationInputError

DiscoveryContext = Literal["project", "create", "edit", "transition"]
DISCOVERY_CONTEXTS: Final[tuple[DiscoveryContext, ...]] = (
    "project",
    "create",
    "edit",
    "transition",
)

MAX_REFERENCE_CHARS: Final = 128
MAX_SEARCH_CHARS: Final = 128

_WORK_ITEM_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}-[0-9]{1,12}$")

ProviderValue = str | int | float | bool | None
T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class WorkItemCaller:
    """Trusted caller identity resolved server-side (never from tool arguments)."""

    workspace_id: str
    user_id: str


@dataclass(frozen=True, slots=True)
class ProviderOption:
    """A provider-defined choice: work-item type, component, link type, state, ..."""

    provider_key: str
    display_name: str
    kind: str
    supported_operations: tuple[str, ...] = ()
    provider_metadata: Mapping[str, ProviderValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ConfigurationField:
    """One field a work item accepts in a context, in neutral terms."""

    provider_key: str
    display_name: str
    kind: str
    required: bool = False
    has_default: bool = False
    default: ProviderOption | tuple[ProviderOption, ...] | ProviderValue = None
    supported_operations: tuple[str, ...] = ()
    allowed_values: tuple[ProviderOption, ...] | None = None
    allowed_values_mode: Literal["inline", "search_required", "none"] = "none"
    custom: bool = False
    provider_metadata: Mapping[str, ProviderValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AssignableUser:
    """A person the work item may be assigned to, scoped to the project."""

    provider_key: str
    display_name: str
    active: bool = True


@dataclass(frozen=True, slots=True)
class Section(Generic[T]):
    """An optional part of a result.

    ``supported=False`` means the provider cannot describe it (distinct from a
    supported section that is empty). ``truncated`` marks a search-bounded
    listing that hit its budget; it never hides a failure.
    """

    supported: bool
    items: tuple[T, ...] = ()
    truncated: bool = False

    @classmethod
    def of(cls, items: tuple[T, ...], truncated: bool = False) -> Section[T]:
        return cls(supported=True, items=items, truncated=truncated)

    @classmethod
    def unsupported(cls) -> Section[T]:
        return cls(supported=False)


@dataclass(frozen=True, slots=True)
class TransitionOption:
    """A workflow transition currently available for one work item."""

    provider_key: str
    display_name: str
    target_state: ProviderOption | None
    fields: tuple[ConfigurationField, ...] = ()
    provider_metadata: Mapping[str, ProviderValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ProjectConfiguration:
    project: str
    work_item_types: Section[ProviderOption]
    components: Section[ProviderOption]
    link_types: Section[ProviderOption]


@dataclass(frozen=True, slots=True)
class CreateConfiguration:
    project: str
    work_item_type: ProviderOption
    fields: Section[ConfigurationField]
    assignable_users: Section[AssignableUser]


@dataclass(frozen=True, slots=True)
class EditConfiguration:
    work_item: str
    project: str
    fields: Section[ConfigurationField]
    assignable_users: Section[AssignableUser]


@dataclass(frozen=True, slots=True)
class TransitionConfiguration:
    work_item: str
    project: str
    transitions: Section[TransitionOption]


DiscoveryResult = (
    ProjectConfiguration
    | CreateConfiguration
    | EditConfiguration
    | TransitionConfiguration
)


def _reference(value: str, label: str) -> str:
    cleaned = value.strip() if isinstance(value, str) else ""
    if not cleaned or len(cleaned) > MAX_REFERENCE_CHARS or not cleaned.isprintable():
        raise WorkItemConfigurationInputError(f"{label} is required and must be short text.")
    return cleaned


def _search(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_SEARCH_CHARS or not cleaned.isprintable():
        raise WorkItemConfigurationInputError("search must be short printable text.")
    return cleaned


def _work_item(value: str) -> str:
    cleaned = _reference(value, "work_item")
    if _WORK_ITEM_KEY.fullmatch(cleaned) is None:
        raise WorkItemConfigurationInputError("work_item must be a work item key.")
    return cleaned.upper()


@dataclass(frozen=True, slots=True)
class ProjectRequest:
    project: str
    context: DiscoveryContext = "project"

    def __post_init__(self) -> None:
        object.__setattr__(self, "project", _reference(self.project, "project"))


@dataclass(frozen=True, slots=True)
class CreateRequest:
    project: str
    work_item_type: str
    search: str | None = None
    context: DiscoveryContext = "create"

    def __post_init__(self) -> None:
        object.__setattr__(self, "project", _reference(self.project, "project"))
        object.__setattr__(
            self, "work_item_type", _reference(self.work_item_type, "work_item_type")
        )
        object.__setattr__(self, "search", _search(self.search))


@dataclass(frozen=True, slots=True)
class EditRequest:
    work_item: str
    search: str | None = None
    context: DiscoveryContext = "edit"

    def __post_init__(self) -> None:
        object.__setattr__(self, "work_item", _work_item(self.work_item))
        object.__setattr__(self, "search", _search(self.search))


@dataclass(frozen=True, slots=True)
class TransitionRequest:
    work_item: str
    context: DiscoveryContext = "transition"

    def __post_init__(self) -> None:
        object.__setattr__(self, "work_item", _work_item(self.work_item))


DiscoveryRequest = ProjectRequest | CreateRequest | EditRequest | TransitionRequest
