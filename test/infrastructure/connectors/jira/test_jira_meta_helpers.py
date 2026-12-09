"""Shared Jira metadata paging and field parsing (#410)."""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from domain.errors import ConnectorError, ConnectorUnavailableError
from infrastructure.connectors.jira.meta_fields import (
    option_identity,
    option_label,
    parse_create_fields,
    parse_edit_fields,
)
from infrastructure.connectors.jira.meta_paging import (
    paged_array,
    paged_createmeta,
    paged_values,
)


def _script(*pages: object):
    calls: list[Mapping[str, str]] = []
    queue = list(pages)

    def request(params: Mapping[str, str]) -> object:
        calls.append(dict(params))
        return queue.pop(0)

    return request, calls


def test_paged_values_follows_start_at_until_is_last() -> None:
    request, calls = _script(
        {"values": [{"id": "1"}, {"id": "2"}], "isLast": False},
        {"values": [{"id": "3"}], "isLast": True},
    )

    values = paged_values(request, page_size=2)

    assert [v["id"] for v in values] == ["1", "2", "3"]
    assert [c["startAt"] for c in calls] == ["0", "2"]
    assert all(c["maxResults"] == "2" for c in calls)


def test_missing_is_last_is_terminal() -> None:
    request, calls = _script({"values": [{"id": "1"}]})

    assert len(paged_values(request)) == 1
    assert len(calls) == 1


def test_empty_non_terminal_page_fails_closed() -> None:
    request, _ = _script({"values": [], "isLast": False})

    with pytest.raises(ConnectorUnavailableError):
        paged_values(request)


def test_page_budget_exhaustion_fails_closed() -> None:
    request, _ = _script(*({"values": [{"id": str(i)}], "isLast": False} for i in range(5)))

    with pytest.raises(ConnectorUnavailableError):
        paged_values(request, max_pages=3)


def test_malformed_pages_are_connector_errors() -> None:
    for page in ([], {"values": {"id": "1"}}, {"nope": 1}):
        request, _ = _script(page)
        with pytest.raises(ConnectorError):
            paged_values(request)


def test_custom_messages_are_used() -> None:
    request, _ = _script({"values": [], "isLast": False})
    with pytest.raises(ConnectorUnavailableError, match="custom unavailable"):
        paged_values(request, unavailable_message="custom unavailable")


def test_token_paging_follows_tokens_when_allowed() -> None:
    request, calls = _script(
        {"values": [{"id": "1"}], "isLast": False, "nextPageToken": "t1"},
        {"values": [{"id": "2"}], "isLast": True},
    )

    values = paged_values(request, allow_tokens=True)

    assert [v["id"] for v in values] == ["1", "2"]
    assert "nextPageToken" not in calls[0]
    assert calls[1]["nextPageToken"] == "t1"
    assert "startAt" not in calls[1]


def test_repeated_token_fails_closed() -> None:
    request, _ = _script(
        {"values": [{"id": "1"}], "isLast": False, "nextPageToken": "t1"},
        {"values": [{"id": "2"}], "isLast": False, "nextPageToken": "t1"},
    )

    with pytest.raises(ConnectorUnavailableError):
        paged_values(request, allow_tokens=True)


def test_missing_token_after_token_paging_started_fails_closed() -> None:
    request, _ = _script(
        {"values": [{"id": "1"}], "isLast": False, "nextPageToken": "t1"},
        {"values": [{"id": "2"}], "isLast": False},
    )

    with pytest.raises(ConnectorUnavailableError):
        paged_values(request, allow_tokens=True)


def test_tokens_are_ignored_when_not_allowed() -> None:
    request, calls = _script(
        {"values": [{"id": "1"}], "isLast": False, "nextPageToken": "t1"},
        {"values": [{"id": "2"}], "isLast": True},
    )

    paged_values(request)

    assert calls[1]["startAt"] == "1"
    assert "nextPageToken" not in calls[1]


def test_paged_array_stops_on_a_short_page() -> None:
    request, calls = _script([{"a": 1}, {"a": 2}], [{"a": 3}])

    items, truncated = paged_array(request, page_size=2)

    assert [i["a"] for i in items] == [1, 2, 3]
    assert truncated is False
    assert [c["startAt"] for c in calls] == ["0", "2"]


def _windowed_request(pages: dict[int, list[Mapping[str, object]]]):
    calls: list[Mapping[str, str]] = []

    def request(params: Mapping[str, str]) -> object:
        calls.append(dict(params))
        return pages.get(int(params["startAt"]), [])

    return request, calls


def test_paged_array_cloud_short_page_is_not_terminal() -> None:
    request, calls = _windowed_request(
        {
            0: [{"a": 1}],
            2: [{"a": 2}, {"a": 3}],
        }
    )

    items, truncated = paged_array(
        request,
        page_size=2,
        max_pages=5,
        stop_on_short_page=False,
        window_cap=10,
    )

    assert [i["a"] for i in items] == [1, 2, 3]
    assert truncated is False
    assert [c["startAt"] for c in calls] == ["0", "2", "4", "6", "8"]


def test_paged_array_cloud_empty_page_is_not_terminal() -> None:
    request, calls = _windowed_request(
        {
            0: [],
            2: [{"a": 1}],
            4: [],
        }
    )

    items, truncated = paged_array(
        request,
        page_size=2,
        max_pages=5,
        stop_on_short_page=False,
        window_cap=6,
    )

    assert [i["a"] for i in items] == [1]
    assert truncated is False
    assert [c["startAt"] for c in calls] == ["0", "2", "4"]


def test_paged_array_cloud_max_items_marks_truncated() -> None:
    request, _calls = _script([{"a": 1}, {"a": 2}])

    items, truncated = paged_array(
        request,
        page_size=2,
        max_items=1,
        stop_on_short_page=False,
    )

    assert [i["a"] for i in items] == [1]
    assert truncated is True


def test_paged_array_cloud_page_budget_marks_truncated() -> None:
    request, calls = _windowed_request({0: [{"a": 1}]})

    items, truncated = paged_array(
        request,
        page_size=2,
        max_pages=2,
        stop_on_short_page=False,
        window_cap=100,
    )

    assert [i["a"] for i in items] == [1]
    assert truncated is True
    assert [c["startAt"] for c in calls] == ["0", "2"]


def test_paged_createmeta_pages_by_total_and_item_key() -> None:
    request, calls = _script(
        {
            "startAt": 0,
            "maxResults": 2,
            "total": 3,
            "issueTypes": [{"id": "1"}, {"id": "2"}],
        },
        {
            "startAt": 2,
            "maxResults": 2,
            "total": 3,
            "issueTypes": [{"id": "3"}],
        },
    )

    values = paged_createmeta(request, items_keys=("issueTypes",), page_size=2)

    assert [v["id"] for v in values] == ["1", "2", "3"]
    assert [c["startAt"] for c in calls] == ["0", "2"]


def test_paged_createmeta_honours_server_capped_max_results() -> None:
    request, calls = _script(
        {
            "startAt": 0,
            "maxResults": 2,
            "total": 5,
            "issueTypes": [{"id": "1"}, {"id": "2"}],
        },
        {
            "startAt": 2,
            "maxResults": 2,
            "total": 5,
            "issueTypes": [{"id": "3"}, {"id": "4"}],
        },
        {
            "startAt": 4,
            "maxResults": 2,
            "total": 5,
            "issueTypes": [{"id": "5"}],
        },
    )

    values = paged_createmeta(request, items_keys=("issueTypes",), page_size=100)

    assert [v["id"] for v in values] == ["1", "2", "3", "4", "5"]
    assert [c["startAt"] for c in calls] == ["0", "2", "4"]
    assert all(c["maxResults"] == "100" for c in calls)


def test_paged_createmeta_accepts_fields_or_results_alias() -> None:
    request, _ = _script(
        {"startAt": 0, "maxResults": 1, "total": 1, "results": [{"id": "f1"}]}
    )

    values = paged_createmeta(request, items_keys=("fields", "results"), page_size=1)

    assert [v["id"] for v in values] == ["f1"]


def test_paged_createmeta_empty_non_terminal_fails_closed() -> None:
    request, _ = _script(
        {"startAt": 0, "maxResults": 2, "total": 4, "issueTypes": []}
    )

    with pytest.raises(ConnectorUnavailableError):
        paged_createmeta(request, items_keys=("issueTypes",), page_size=2)


def test_paged_array_reports_truncation_at_the_page_budget() -> None:
    request, _ = _script(*([{"a": 1}, {"a": 2}] for _ in range(5)))

    items, truncated = paged_array(request, page_size=2, max_pages=2)

    assert len(items) == 4
    assert truncated is True


def test_paged_array_reports_truncation_at_the_item_budget() -> None:
    request, _ = _script([{"a": 1}, {"a": 2}], [{"a": 3}, {"a": 4}])

    items, truncated = paged_array(request, page_size=2, max_items=3)

    assert len(items) == 3
    assert truncated is True


def test_paged_array_rejects_a_non_list_page() -> None:
    request, _ = _script({"values": []})
    with pytest.raises(ConnectorError):
        paged_array(request)


def test_parse_create_fields_reads_generic_attributes() -> None:
    fields = parse_create_fields(
        [
            {
                "fieldId": "customfield_10001",
                "name": "Team",
                "required": True,
                "hasDefaultValue": False,
                "schema": {"type": "array", "items": "option", "custom": "x:select"},
                "allowedValues": [{"id": "1", "value": "A"}, "junk"],
                "operations": ["set", "add", 3],
                "autoCompleteUrl": "https://example/search",
            },
            {"name": "no id"},
            {"fieldId": 7},
        ]
    )

    [team] = fields
    assert team.field_id == "customfield_10001"
    assert (team.name, team.required, team.has_default) == ("Team", True, False)
    assert team.is_array and team.is_custom
    assert team.schema_custom == "x:select"
    assert team.schema_items == "option"
    assert team.allowed_raw == ({"id": "1", "value": "A"},)
    assert team.operations == ("set", "add")
    assert team.can("set") and not team.can("remove")
    assert team.has_search_source is True


def test_parse_edit_fields_tolerates_non_object_entries() -> None:
    fields = parse_edit_fields(
        {"summary": {"operations": ["set"], "name": "Summary"}, "broken": "nope"}
    )

    by_id = {f.field_id: f for f in fields}
    assert by_id["summary"].can("set")
    assert by_id["broken"].operations == ()
    assert by_id["broken"].name == "broken"
    assert by_id["broken"].allowed_raw is None


def test_option_label_and_identity() -> None:
    assert option_label({"name": "High"}) == "High"
    assert option_label({"value": "A"}) == "A"
    assert option_label({"id": "1"}) is None
    assert option_identity({"id": 5, "name": "x"}) == "5"
    assert option_identity({"key": "K", "name": "x"}) == "K"
    assert option_identity({"name": "x"}) == "x"
    assert option_identity({}) is None
