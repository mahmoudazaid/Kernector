"""Jira work-item metadata reader and client ``get_json`` (#410)."""

from __future__ import annotations

from collections.abc import Mapping

import httpx
import pytest

from domain.errors import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorNotFoundError,
    ConnectorUnavailableError,
)
from infrastructure.connectors.jira.client import HttpJiraClient
from infrastructure.connectors.jira.data_center import HttpJiraDataCenterClient
from infrastructure.connectors.jira.errors import JiraRateLimitError
from infrastructure.connectors.jira.work_item_meta import (
    MAX_ASSIGNABLE_USERS,
    JiraWorkItemMetaReader,
)


class _Client:
    def __init__(self, responses: Mapping[str, object]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, str]]] = []

    def get_json(self, path: str, *, params: Mapping[str, str] | None = None) -> object:
        self.calls.append((path, dict(params or {})))
        return self.responses[path]


def test_issue_types_skip_malformed_entries_and_quote_the_project() -> None:
    client = _Client(
        {
            "/issue/createmeta/E%2FNG/issuetypes": {
                "values": [{"id": 1, "name": "Bug", "subtask": True}, {"name": "x"}, "junk"],
                "isLast": True,
            }
        }
    )

    [bug] = JiraWorkItemMetaReader(client, "data_center").issue_types("E/NG")

    assert (bug.type_id, bug.name, bug.subtask) == ("1", "Bug", True)


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("components", "/project/ENG/components", {"not": "a list"}),
        ("link_types", "/issueLinkType", {"issueLinkTypes": "nope"}),
        ("edit_fields", "/issue/ENG-1/editmeta", {"fields": []}),
        ("transitions", "/issue/ENG-1/transitions", {"transitions": {}}),
        ("owning_project", "/issue/ENG-1", {"fields": {"project": {}}}),
    ],
)
def test_malformed_payloads_raise_instead_of_returning_empty(method, path, payload) -> None:  # noqa: ANN001
    reader = JiraWorkItemMetaReader(_Client({path: payload}), "cloud")
    argument = "ENG" if method == "components" else "ENG-1"

    with pytest.raises(ConnectorError):
        (getattr(reader, method)(*([] if method == "link_types" else [argument])))


def test_assignable_users_need_exactly_one_scope_and_use_edition_parameters() -> None:
    cloud = _Client({"/user/assignable/search": []})
    dc = _Client({"/user/assignable/search": []})
    reader_cloud = JiraWorkItemMetaReader(cloud, "cloud")
    reader_dc = JiraWorkItemMetaReader(dc, "data_center")

    reader_cloud.assignable_users(project_key="ENG", search="ada")
    first_cloud_pages = len(cloud.calls)
    reader_cloud.assignable_users(project_key="ENG")
    reader_dc.assignable_users(project_key="ENG")

    # Cloud scans every startAt window through the 1,000-user ceiling; assert
    # edition params on the first page of each assignable_users invocation.
    assert cloud.calls[0][1]["query"] == "ada" and "username" not in cloud.calls[0][1]
    assert cloud.calls[first_cloud_pages][1]["query"] == "" and (
        "username" not in cloud.calls[first_cloud_pages][1]
    )
    assert first_cloud_pages == 20
    assert dc.calls[0][1]["username"] == "." and "query" not in dc.calls[0][1]
    for reader in (reader_cloud, reader_dc):
        with pytest.raises(ConnectorError):
            reader.assignable_users()
        with pytest.raises(ConnectorError):
            reader.assignable_users(project_key="A", issue_key="A-1")


def test_assignable_users_identity_prefers_account_id_then_name() -> None:
    client = _Client(
        {
            "/user/assignable/search": [
                {"accountId": "acc", "name": "n", "displayName": "Ada"},
                {"name": "bob", "key": "JIRAUSER1", "displayName": "Bob", "active": False},
                {"displayName": "no identity"},
            ]
        }
    )

    users, truncated = JiraWorkItemMetaReader(client, "data_center").assignable_users(
        project_key="ENG"
    )

    assert [(u.user_ref, u.active) for u in users] == [("acc", True), ("bob", False)]
    assert truncated is False


def test_assignable_users_are_capped() -> None:
    big = [{"accountId": f"a{i}", "displayName": f"U{i}"} for i in range(1000)]

    class _Paged:
        def get_json(self, path, *, params=None):  # noqa: ANN001, ANN201
            start, size = int(params["startAt"]), int(params["maxResults"])  # type: ignore[index]
            return big[start : start + size]

    users, truncated = JiraWorkItemMetaReader(_Paged(), "cloud").assignable_users(
        project_key="ENG"
    )

    assert len(users) == MAX_ASSIGNABLE_USERS and truncated is True


def test_cloud_assignable_users_continue_after_a_short_page() -> None:
    pages = {
        0: [{"accountId": "a1", "displayName": "Ada"}],
        50: [{"accountId": "a2", "displayName": "Bob"}, {"accountId": "a3", "displayName": "Cy"}],
    }
    starts: list[int] = []

    class _ShortThenMore:
        def get_json(self, path, *, params=None):  # noqa: ANN001, ANN201
            start = int(params["startAt"])  # type: ignore[index]
            starts.append(start)
            return pages.get(start, [])

    users, truncated = JiraWorkItemMetaReader(_ShortThenMore(), "cloud").assignable_users(
        project_key="ENG"
    )

    assert [u.user_ref for u in users] == ["a1", "a2", "a3"]
    assert truncated is False
    assert starts == list(range(0, 1000, 50))


def test_cloud_assignable_users_continue_after_an_empty_page() -> None:
    pages = {
        0: [],
        50: [{"accountId": "a1", "displayName": "Ada"}],
        100: [],
    }
    starts: list[int] = []

    class _EmptyThenMore:
        def get_json(self, path, *, params=None):  # noqa: ANN001, ANN201
            start = int(params["startAt"])  # type: ignore[index]
            starts.append(start)
            return pages.get(start, [])

    users, truncated = JiraWorkItemMetaReader(_EmptyThenMore(), "cloud").assignable_users(
        project_key="ENG"
    )

    assert [u.user_ref for u in users] == ["a1"]
    assert truncated is False
    assert starts == list(range(0, 1000, 50))


# -- real clients: get_json uses the shared secret-free error mapping --------
def _cloud(handler) -> HttpJiraClient:  # noqa: ANN001
    return HttpJiraClient("tok", "cloud-1", transport=httpx.MockTransport(handler))


def _dc(handler) -> HttpJiraDataCenterClient:  # noqa: ANN001
    return HttpJiraDataCenterClient(
        "https://jira.example.com/jira", "tok", transport=httpx.MockTransport(handler)
    )


@pytest.mark.parametrize("build", [_cloud, _dc])
def test_get_json_returns_any_json_body_and_sends_params(build) -> None:  # noqa: ANN001
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[{"a": 1}])

    body = build(handler).get_json("/user/assignable/search", params={"project": "ENG"})

    assert body == [{"a": 1}]
    assert seen[0].method == "GET"
    assert seen[0].url.params["project"] == "ENG"
    assert "/rest/api/" in str(seen[0].url) or "/ex/jira/cloud-1/rest/api/3" in str(seen[0].url)


@pytest.mark.parametrize("build", [_cloud, _dc])
@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, ConnectorAuthError),
        (403, ConnectorAuthError),
        (404, ConnectorNotFoundError),
        (429, JiraRateLimitError),
        (503, ConnectorUnavailableError),
    ],
)
def test_get_json_maps_http_failures_without_leaking_bodies(build, status, expected) -> None:  # noqa: ANN001
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text="Bearer tok leaked body")

    with pytest.raises(expected) as raised:
        build(handler).get_json("/issue/ENG-1/editmeta")

    assert "leaked" not in str(raised.value) and "tok" not in str(raised.value)
