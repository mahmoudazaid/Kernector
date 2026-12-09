"""Cloud and Data Center satisfy one work-item configuration contract (#410)."""

from __future__ import annotations

import pytest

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
    CreateConfiguration,
    CreateRequest,
    EditConfiguration,
    EditRequest,
    ProjectConfiguration,
    ProjectRequest,
    TransitionConfiguration,
    TransitionRequest,
)
from domain.errors import (
    ConnectorNetworkError,
    ConnectorNotFoundError,
    ConnectorTimeoutError,
    ConnectorUnavailableError,
)
from infrastructure.connectors.jira.errors import JiraRateLimitError
from test.composition.work_item_config_contract.harness import (
    TOKEN_A,
    TOKEN_B,
    WS_A,
    WS_B,
    WS_C,
)


def _project(h, project: str = "ENG") -> ProjectConfiguration:  # noqa: ANN001
    result = h.use_case().execute(h.caller(), ProjectRequest(project=project))
    assert isinstance(result, ProjectConfiguration)
    return result


def _create(h, **kwargs) -> CreateConfiguration:  # noqa: ANN001, ANN003
    request = CreateRequest(**{"project": "ENG", "work_item_type": "10001", **kwargs})
    result = h.use_case().execute(h.caller(), request)
    assert isinstance(result, CreateConfiguration)
    return result


# -- project context ---------------------------------------------------
def test_project_context_lists_types_components_and_link_types(harness) -> None:  # noqa: ANN001
    result = _project(harness)

    # Five types span three pages of two: pagination is followed to the end.
    assert [t.provider_key for t in result.work_item_types.items] == [
        "10001",
        "10002",
        "10003",
        "10004",
        "10005",
    ]
    assert result.work_item_types.items[2].provider_metadata == {"subtask": True}
    assert result.work_item_types.items[0].kind == "work_item_type"
    assert [c.display_name for c in result.components.items] == ["API", "UI"]
    [link] = result.link_types.items
    assert (link.provider_key, link.display_name, link.kind) == ("1", "Blocks", "link_type")
    assert link.provider_metadata == {"inward": "is blocked by", "outward": "blocks"}


def test_pagination_markers_follow_the_edition(harness) -> None:  # noqa: ANN001
    _project(harness)

    type_calls = [q for p, q in harness.jira_a.calls if p.endswith("/issuetypes")]
    assert len(type_calls) == 3
    # Cloud createmeta and Data Center both page with startAt / maxResults.
    assert [q["startAt"] for q in type_calls] == ["0", "2", "4"]
    assert all("nextPageToken" not in q for q in type_calls)


def test_supported_empty_is_distinct_from_unsupported(harness) -> None:  # noqa: ANN001
    harness.jira_a.projects["ENG"]["components"] = []
    harness.jira_a.link_types = None  # issue linking disabled -> 404

    result = _project(harness)

    assert result.components.supported is True and result.components.items == ()
    assert result.link_types.supported is False and result.link_types.items == ()


def test_missing_createmeta_on_an_existing_project_is_unsupported(harness) -> None:  # noqa: ANN001
    harness.jira_a.fail("/issuetypes", ConnectorNotFoundError("no createmeta"))

    with pytest.raises(UnsupportedCapabilityError):
        _project(harness)
    with pytest.raises(UnsupportedCapabilityError):
        _create(harness)


def test_unknown_project_is_not_found(harness) -> None:  # noqa: ANN001
    harness.jira_a.projects.pop("ENG")

    with pytest.raises(WorkItemNotFoundError):
        _project(harness)


# -- create context ----------------------------------------------------
def test_create_context_describes_fields_defaults_and_allowed_values(harness) -> None:  # noqa: ANN001
    result = _create(harness)

    assert result.work_item_type.display_name == "Bug"
    fields = {f.provider_key: f for f in result.fields.items}
    assert fields["summary"].required and fields["summary"].kind == "text"
    assert fields["summary"].allowed_values is None
    assert fields["assignee"].kind == "user"
    assert fields["assignee"].provider_metadata.get("is_assignee") is True
    assert fields["reporter"].kind == "user"
    assert "is_assignee" not in fields["reporter"].provider_metadata
    priority = fields["priority"]
    assert priority.has_default and priority.default.display_name == "Medium"
    assert [o.display_name for o in priority.allowed_values] == ["High", "Medium"]
    assert priority.allowed_values_mode == "inline"
    labels = fields["labels"]
    assert labels.has_default and labels.kind == "multi_text"
    assert [o.display_name for o in labels.default] == ["backend", "urgent"]
    team = fields["customfield_10100"]
    assert team.custom is True and team.required is True
    assert team.kind == "choice"
    assert [o.display_name for o in team.allowed_values] == ["Alpha"]
    searchable = fields["customfield_10200"]
    assert searchable.kind == "multi_choice"
    assert searchable.allowed_values is None
    assert searchable.allowed_values_mode == "search_required"


def test_create_type_can_be_named_and_unknown_types_are_not_found(harness) -> None:  # noqa: ANN001
    assert _create(harness, work_item_type="bug").work_item_type.provider_key == "10001"
    with pytest.raises(WorkItemNotFoundError):
        _create(harness, work_item_type="Nonexistent")


def test_create_type_without_createmeta_fields_is_unsupported_not_empty(harness) -> None:  # noqa: ANN001
    harness.jira_a.projects["ENG"]["fields"].pop("10002")

    result = _create(harness, work_item_type="10002")

    assert result.fields.supported is False


def test_create_users_are_project_scoped_and_searchable(harness) -> None:  # noqa: ANN001
    everyone = _create(harness)
    narrowed = _create(harness, search="ada")

    assert {u.provider_key for u in everyone.assignable_users.items} == {
        "acc-ENG-1",
        "acc-ENG-2",
        "acc-ENG-3",
    }
    assert all("OPS" not in u.display_name for u in everyone.assignable_users.items)
    assert [u.display_name for u in narrowed.assignable_users.items] == ["Ada ENG"]
    user_queries = [q for p, q in harness.jira_a.calls if "assignable" in p]
    assert user_queries and all(q["project"] == "ENG" for q in user_queries)
    key = "query" if harness.edition == "cloud" else "username"
    assert user_queries[-1][key] == "ada"
    assert [u.active for u in everyone.assignable_users.items][-1] is False
    assert harness.jira_b.calls == []


def test_assignable_users_are_bounded_and_marked_truncated(harness) -> None:  # noqa: ANN001
    harness.jira_a.users["ENG"] = [
        {"accountId": f"a{i}", "name": f"u{i}", "displayName": f"User {i}"}
        for i in range(500)
    ]

    result = _create(harness)

    assert len(result.assignable_users.items) == 200
    assert result.assignable_users.truncated is True


# -- partial / incomplete listings ------------------------------------
@pytest.mark.parametrize("broken", ["empty_non_terminal", "endless"])
def test_incomplete_page_sequences_fail_closed(harness, broken: str) -> None:  # noqa: ANN001
    harness.jira_a.broken = broken  # type: ignore[assignment]

    with pytest.raises(TemporarilyUnavailableError):
        _project(harness)
    with pytest.raises(TemporarilyUnavailableError):
        _create(harness)


# -- edit context ------------------------------------------------------
def test_edit_context_resolves_the_owning_project_before_reading_metadata(harness) -> None:  # noqa: ANN001
    result = harness.use_case().execute(harness.caller(), EditRequest(work_item="eng-1"))

    assert isinstance(result, EditConfiguration)
    assert (result.work_item, result.project) == ("ENG-1", "ENG")
    fields = {f.provider_key: f for f in result.fields.items}
    assert fields["summary"].supported_operations == ("set",)
    assert fields["components"].kind == "multi_component"
    assert "remove" in fields["components"].supported_operations
    assert {u.provider_key for u in result.assignable_users.items} >= {"acc-ENG-1"}
    paths = harness.jira_a.paths()
    assert paths.index("/issue/ENG-1") < paths.index("/issue/ENG-1/editmeta")
    assert all(q["project"] == "ENG" for p, q in harness.jira_a.calls if "assignable" in p)


def test_edit_uses_the_resolved_project_not_the_key_prefix(harness) -> None:  # noqa: ANN001
    # ENG-1 was moved into OPS; OPS is not in this workspace's selection.
    harness.jira_a.issues["ENG-1"] = "OPS"

    with pytest.raises(PermissionDeniedError):
        harness.use_case().execute(harness.caller(), EditRequest(work_item="ENG-1"))

    assert harness.jira_a.metadata_paths() == []
    assert not [p for p in harness.jira_a.paths() if "assignable" in p]


def test_edit_and_transition_for_unknown_items_are_not_found(harness) -> None:  # noqa: ANN001
    for request in (EditRequest(work_item="ENG-99"), TransitionRequest(work_item="ENG-99")):
        with pytest.raises(WorkItemNotFoundError):
            harness.use_case().execute(harness.caller(), request)
    assert harness.jira_a.metadata_paths() == []


# -- transition context ------------------------------------------------
def test_transition_context_lists_transitions_with_their_fields(harness) -> None:  # noqa: ANN001
    result = harness.use_case().execute(
        harness.caller(), TransitionRequest(work_item="ENG-1")
    )

    assert isinstance(result, TransitionConfiguration)
    done, start = result.transitions.items
    assert (done.provider_key, done.display_name) == ("31", "Done")
    assert done.target_state is not None and done.target_state.display_name == "Done"
    [resolution] = done.fields
    assert resolution.required and resolution.kind == "choice"
    assert [o.display_name for o in resolution.allowed_values] == ["Fixed"]
    assert start.fields == ()
    assert not [p for p in harness.jira_a.paths() if p.endswith("/editmeta")]


def test_transition_supported_empty_and_unsupported_differ(harness) -> None:  # noqa: ANN001
    harness.jira_a.transitions["ENG-1"] = []
    empty = harness.use_case().execute(harness.caller(), TransitionRequest(work_item="ENG-1"))
    assert empty.transitions.supported is True and empty.transitions.items == ()

    harness.jira_a.fail("/transitions", ConnectorNotFoundError("gone"))
    gone = harness.use_case().execute(harness.caller(), TransitionRequest(work_item="ENG-1"))
    assert gone.transitions.supported is False


# -- failure taxonomy through the full stack ---------------------------
@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (JiraRateLimitError(30), RateLimitedError),
        (ConnectorNetworkError("down"), ConnectionFailedError),
        (ConnectorTimeoutError("slow"), ConnectionFailedError),
        (ConnectorUnavailableError("HTTP 503"), TemporarilyUnavailableError),
    ],
)
def test_transport_failures_keep_their_category(harness, failure, expected) -> None:  # noqa: ANN001
    harness.jira_a.fail("", failure)

    for request in (
        ProjectRequest(project="ENG"),
        CreateRequest(project="ENG", work_item_type="10001"),
        EditRequest(work_item="ENG-1"),
        TransitionRequest(work_item="ENG-1"),
    ):
        with pytest.raises(expected) as raised:
            harness.use_case().execute(harness.caller(), request)
        assert type(raised.value) is expected


def test_rejected_credentials_are_permission_denied(harness) -> None:  # noqa: ANN001
    harness.reject_auth()

    with pytest.raises(PermissionDeniedError):
        _project(harness)


def test_disconnected_workspace_is_missing_configuration(harness) -> None:  # noqa: ANN001
    harness.disconnect()

    with pytest.raises(MissingConfigurationError):
        _project(harness)
    assert harness.jira_a.calls == []


def test_workspace_without_an_edition_is_missing_configuration(harness) -> None:  # noqa: ANN001
    with pytest.raises(MissingConfigurationError):
        harness.use_case(WS_C).execute(
            harness.caller(WS_C), ProjectRequest(project="ENG")
        )


# -- authorization and isolation ---------------------------------------
def test_project_outside_the_workspace_selection_is_denied_before_the_provider(harness) -> None:  # noqa: ANN001
    harness.jira_a.add_project("SEC", types=[{"id": "1", "name": "Bug"}])

    for request in (
        ProjectRequest(project="SEC"),
        CreateRequest(project="SEC", work_item_type="1"),
    ):
        with pytest.raises(PermissionDeniedError):
            harness.use_case().execute(harness.caller(), request)

    assert harness.jira_a.calls == []


def test_non_members_are_denied_before_the_provider(harness) -> None:  # noqa: ANN001
    with pytest.raises(PermissionDeniedError):
        harness.use_case().execute(
            harness.caller(user_id="usr_stranger"), ProjectRequest(project="ENG")
        )

    assert harness.jira_a.calls == []


def test_a_workspace_bound_use_case_rejects_callers_of_another_workspace(harness) -> None:  # noqa: ANN001
    with pytest.raises(PermissionDeniedError):
        harness.use_case(WS_A).execute(harness.caller(WS_B), ProjectRequest(project="ENG"))

    assert harness.jira_a.calls == [] and harness.jira_b.calls == []


def test_two_workspaces_never_see_each_others_projects_or_credentials(harness) -> None:  # noqa: ANN001
    # ws_b selected OPS only; ENG belongs to ws_a.
    with pytest.raises(PermissionDeniedError):
        harness.use_case(WS_B).execute(harness.caller(WS_B), ProjectRequest(project="ENG"))
    assert harness.jira_a.calls == [] and harness.jira_b.calls == []

    in_b = harness.use_case(WS_B).execute(harness.caller(WS_B), ProjectRequest(project="OPS"))
    in_a = _project(harness)

    assert in_b.project == "OPS" and in_a.project == "ENG"
    assert harness.jira_a.calls and harness.jira_b.calls
    assert all("OPS" not in p for p, _ in harness.jira_a.calls)
    assert all("ENG" not in p for p, _ in harness.jira_b.calls)


def test_results_never_carry_credentials(harness) -> None:  # noqa: ANN001
    text = repr(_create(harness)) + repr(_project(harness))

    assert TOKEN_A not in text and TOKEN_B not in text
