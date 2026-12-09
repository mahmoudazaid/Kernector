"""Application boundary for work-item configuration discovery (#410)."""

from __future__ import annotations

import pytest

from application.errors import (
    JiraDataCenterCredentialsRejectedError,
    JiraEditionNotSelectedError,
    JiraNotConnectedError,
)
from application.work_items.discover import DiscoverWorkItemConfiguration
from application.work_items.errors import (
    ConnectionFailedError,
    MissingConfigurationError,
    PermissionDeniedError,
    RateLimitedError,
    TemporarilyUnavailableError,
    UnsupportedCapabilityError,
    WorkItemConfigurationInputError,
    WorkItemNotFoundError,
)
from application.work_items.models import (
    AssignableUser,
    CreateConfiguration,
    CreateRequest,
    EditConfiguration,
    EditRequest,
    ProjectConfiguration,
    ProjectRequest,
    ProviderOption,
    Section,
    TransitionConfiguration,
    TransitionRequest,
    WorkItemCaller,
)
from domain.errors import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorNetworkError,
    ConnectorNotFoundError,
    ConnectorRateLimitError,
    ConnectorTimeoutError,
    ConnectorUnavailableError,
)
from infrastructure.connectors.jira.errors import JiraRateLimitError

WS = "ws_a"
CALLER = WorkItemCaller(workspace_id=WS, user_id="usr_1")


class _Authorizer:
    def __init__(self, allowed_projects: frozenset[str] = frozenset({"ENG"})) -> None:
        self.allowed_projects = allowed_projects
        self.events: list[str] = []

    def authorize_workspace(self, caller: WorkItemCaller) -> None:
        self.events.append("workspace")

    def authorize_project(self, caller: WorkItemCaller, project: str) -> None:
        self.events.append(f"project:{project}")
        if project not in self.allowed_projects:
            raise PermissionDeniedError()


class _Discovery:
    def __init__(self, events: list[str], owner: str = "ENG") -> None:
        self.events = events
        self.owner = owner
        self.failure: Exception | None = None

    def _hit(self, name: str) -> None:
        self.events.append(f"provider:{name}")
        if self.failure is not None:
            raise self.failure

    def owning_project(self, work_item: str) -> str:
        self._hit("owning_project")
        return self.owner

    def project_configuration(self, project: str) -> ProjectConfiguration:
        self._hit("project")
        empty: Section[ProviderOption] = Section.of(())
        return ProjectConfiguration(project, empty, empty, Section.unsupported())

    def create_configuration(
        self, project: str, work_item_type: str, search: str | None
    ) -> CreateConfiguration:
        self._hit(f"create:{search}")
        return CreateConfiguration(
            project,
            ProviderOption(work_item_type, "Bug", "work_item_type"),
            Section.of(()),
            Section.of((AssignableUser("u1", "Ada"),)),
        )

    def edit_configuration(
        self, work_item: str, project: str, search: str | None
    ) -> EditConfiguration:
        self._hit("edit")
        return EditConfiguration(work_item, project, Section.of(()), Section.of(()))

    def transition_configuration(
        self, work_item: str, project: str
    ) -> TransitionConfiguration:
        self._hit("transition")
        return TransitionConfiguration(work_item, project, Section.of(()))


def _use_case(
    *, owner: str = "ENG", allowed: frozenset[str] = frozenset({"ENG"})
) -> tuple[DiscoverWorkItemConfiguration, _Authorizer, _Discovery]:
    authorizer = _Authorizer(allowed)
    discovery = _Discovery(authorizer.events, owner)
    use_case = DiscoverWorkItemConfiguration(
        workspace_id=WS, authorizer=authorizer, discovery=discovery
    )
    return use_case, authorizer, discovery


def test_project_context_authorizes_before_the_provider_call() -> None:
    use_case, authorizer, _ = _use_case()

    result = use_case.execute(CALLER, ProjectRequest(project="ENG"))

    assert isinstance(result, ProjectConfiguration)
    assert authorizer.events == ["workspace", "project:ENG", "provider:project"]
    # Supported-empty and unsupported stay distinguishable.
    assert result.components.supported is True and result.components.items == ()
    assert result.link_types.supported is False


def test_create_context_passes_type_and_search() -> None:
    use_case, authorizer, _ = _use_case()

    result = use_case.execute(
        CALLER, CreateRequest(project="ENG", work_item_type="10001", search=" ada ")
    )

    assert isinstance(result, CreateConfiguration)
    assert result.assignable_users.items[0].display_name == "Ada"
    assert authorizer.events[-1] == "provider:create:ada"


def test_unauthorized_project_never_reaches_the_provider() -> None:
    use_case, authorizer, _ = _use_case(allowed=frozenset())

    with pytest.raises(PermissionDeniedError):
        use_case.execute(CALLER, ProjectRequest(project="ENG"))
    with pytest.raises(PermissionDeniedError):
        use_case.execute(CALLER, CreateRequest(project="ENG", work_item_type="1"))

    assert not [e for e in authorizer.events if e.startswith("provider:")]


def test_caller_from_another_workspace_is_denied_before_anything_else() -> None:
    use_case, authorizer, _ = _use_case()

    with pytest.raises(PermissionDeniedError):
        use_case.execute(
            WorkItemCaller(workspace_id="ws_b", user_id="usr_1"),
            ProjectRequest(project="ENG"),
        )

    assert authorizer.events == []


def test_edit_resolves_owning_project_then_authorizes_before_metadata() -> None:
    use_case, authorizer, _ = _use_case(owner="ENG")

    result = use_case.execute(CALLER, EditRequest(work_item="eng-7"))

    assert isinstance(result, EditConfiguration)
    assert result.work_item == "ENG-7"
    assert authorizer.events == [
        "workspace",
        "provider:owning_project",
        "workspace",
        "project:ENG",
        "provider:edit",
    ]


def test_edit_for_a_moved_item_authorizes_the_resolved_project_not_the_key_prefix() -> None:
    use_case, authorizer, _ = _use_case(owner="OPS", allowed=frozenset({"ENG"}))

    with pytest.raises(PermissionDeniedError):
        use_case.execute(CALLER, EditRequest(work_item="ENG-7"))

    assert "project:OPS" in authorizer.events
    assert "provider:edit" not in authorizer.events


def test_transition_resolves_owning_project_then_authorizes() -> None:
    use_case, authorizer, _ = _use_case(owner="OPS", allowed=frozenset({"OPS"}))

    result = use_case.execute(CALLER, TransitionRequest(work_item="ENG-7"))

    assert isinstance(result, TransitionConfiguration)
    assert result.project == "OPS"
    assert authorizer.events.index("project:OPS") < authorizer.events.index(
        "provider:transition"
    )


def test_unauthorized_owning_project_never_reads_metadata() -> None:
    use_case, authorizer, _ = _use_case(owner="OPS", allowed=frozenset({"ENG"}))

    with pytest.raises(PermissionDeniedError):
        use_case.execute(CALLER, TransitionRequest(work_item="ENG-7"))

    assert authorizer.events[-1] == "project:OPS"


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (ConnectorAuthError("x"), PermissionDeniedError),
        (JiraDataCenterCredentialsRejectedError("x"), PermissionDeniedError),
        (ConnectorNotFoundError("x"), WorkItemNotFoundError),
        (ConnectorRateLimitError("x"), RateLimitedError),
        (JiraRateLimitError(30), RateLimitedError),
        (ConnectorTimeoutError("x"), ConnectionFailedError),
        (ConnectorNetworkError("x"), ConnectionFailedError),
        (ConnectorUnavailableError("x"), TemporarilyUnavailableError),
        (ConnectorError("x"), TemporarilyUnavailableError),
        (JiraEditionNotSelectedError("x"), MissingConfigurationError),
        (JiraNotConnectedError("x"), MissingConfigurationError),
        (UnsupportedCapabilityError(), UnsupportedCapabilityError),
    ],
)
def test_provider_failures_map_to_distinct_taxonomy_types(
    failure: Exception, expected: type[Exception]
) -> None:
    use_case, _, discovery = _use_case()
    discovery.failure = failure

    for request in (
        ProjectRequest(project="ENG"),
        CreateRequest(project="ENG", work_item_type="1"),
        EditRequest(work_item="ENG-1"),
        TransitionRequest(work_item="ENG-1"),
    ):
        with pytest.raises(expected) as raised:
            use_case.execute(CALLER, request)
        assert type(raised.value) is expected


def test_rate_limit_keeps_the_retry_hint() -> None:
    use_case, _, discovery = _use_case()
    discovery.failure = JiraRateLimitError(42)

    with pytest.raises(RateLimitedError) as raised:
        use_case.execute(CALLER, ProjectRequest(project="ENG"))

    assert raised.value.retry_after_seconds == 42


def test_failures_never_become_empty_or_unsupported_results() -> None:
    use_case, _, discovery = _use_case()
    discovery.failure = ConnectorUnavailableError("incomplete pages")

    with pytest.raises(TemporarilyUnavailableError):
        use_case.execute(CALLER, ProjectRequest(project="ENG"))


def test_unknown_exceptions_are_not_swallowed() -> None:
    use_case, _, discovery = _use_case()
    discovery.failure = RuntimeError("bug")

    with pytest.raises(RuntimeError, match="bug"):
        use_case.execute(CALLER, ProjectRequest(project="ENG"))


def test_taxonomy_messages_are_fixed_and_provider_text_free() -> None:
    use_case, _, discovery = _use_case()
    discovery.failure = ConnectorAuthError("Bearer sk-secret from https://jira.example.com")

    with pytest.raises(PermissionDeniedError) as raised:
        use_case.execute(CALLER, ProjectRequest(project="ENG"))

    assert "sk-secret" not in str(raised.value)
    assert raised.value.__cause__ is None


@pytest.mark.parametrize(
    "build",
    [
        lambda: ProjectRequest(project="  "),
        lambda: CreateRequest(project="ENG", work_item_type=""),
        lambda: CreateRequest(project="ENG", work_item_type="1", search="x" * 500),
        lambda: EditRequest(work_item="not a key"),
        lambda: TransitionRequest(work_item="../ENG-1"),
    ],
)
def test_invalid_input_is_rejected_before_any_call(build) -> None:  # noqa: ANN001
    with pytest.raises(WorkItemConfigurationInputError):
        build()


def test_blank_search_is_treated_as_absent() -> None:
    assert CreateRequest(project="ENG", work_item_type="1", search="  ").search is None
