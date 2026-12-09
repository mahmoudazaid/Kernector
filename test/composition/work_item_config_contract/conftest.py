"""Register work-item configuration harnesses; every contract test runs per edition."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from test.composition.work_item_config_contract.harness import (
    CloudHarness,
    DataCenterHarness,
)


def _refuse_network(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("contract tests must not open network connections")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket.socket, "connect", _refuse_network)
    monkeypatch.setattr(socket, "create_connection", _refuse_network)


@pytest.fixture(params=(CloudHarness, DataCenterHarness), ids=lambda cls: cls.__name__)
def harness(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    h = request.param(tmp_path, monkeypatch)
    _seed(h.jira_a, "ENG", "ENG-1")
    _seed(h.jira_b, "OPS", "OPS-1")
    return h


def _seed(jira, project: str, issue: str) -> None:  # noqa: ANN001
    jira.add_project(
        project,
        types=[
            {"id": "10001", "name": "Bug", "subtask": False},
            {"id": "10002", "name": "Task", "subtask": False},
            {"id": "10003", "name": "Sub-task", "subtask": True},
            {"id": "10004", "name": "Epic", "subtask": False},
            {"id": "10005", "name": "Story", "subtask": False},
        ],
        components=[{"id": "1", "name": "API"}, {"id": "2", "name": "UI"}],
        fields={
            "10001": [
                {
                    "fieldId": "summary",
                    "name": "Summary",
                    "required": True,
                    "hasDefaultValue": False,
                    "operations": ["set"],
                    "schema": {"type": "string", "system": "summary"},
                },
                {
                    "fieldId": "assignee",
                    "name": "Assignee",
                    "required": False,
                    "hasDefaultValue": False,
                    "operations": ["set"],
                    "schema": {"type": "user", "system": "assignee"},
                },
                {
                    "fieldId": "reporter",
                    "name": "Reporter",
                    "required": False,
                    "hasDefaultValue": False,
                    "operations": ["set"],
                    "schema": {"type": "user", "system": "reporter"},
                },
                {
                    "fieldId": "priority",
                    "name": "Priority",
                    "required": False,
                    "hasDefaultValue": True,
                    "defaultValue": {"id": "3", "name": "Medium"},
                    "operations": ["set"],
                    "schema": {"type": "priority", "system": "priority"},
                    "allowedValues": [
                        {"id": "2", "name": "High"},
                        {"id": "3", "name": "Medium"},
                    ],
                },
                {
                    "fieldId": "labels",
                    "name": "Labels",
                    "required": False,
                    "hasDefaultValue": True,
                    "defaultValue": [
                        {"id": "10", "name": "backend"},
                        {"id": "11", "name": "urgent"},
                    ],
                    "operations": ["add", "set", "remove"],
                    "schema": {"type": "array", "items": "string", "system": "labels"},
                    "allowedValues": [
                        {"id": "10", "name": "backend"},
                        {"id": "11", "name": "urgent"},
                    ],
                },
                {
                    "fieldId": "customfield_10100",
                    "name": "Team",
                    "required": True,
                    "hasDefaultValue": False,
                    "operations": ["set"],
                    "schema": {
                        "type": "option",
                        "custom": "com.atlassian.jira.plugin.system.customfieldtypes:select",
                        "customId": 10100,
                    },
                    "allowedValues": [{"id": "a", "value": "Alpha"}],
                },
                {
                    "fieldId": "customfield_10200",
                    "name": "Owner group",
                    "required": False,
                    "operations": ["set"],
                    "schema": {"type": "array", "items": "option", "custom": "x:cascade"},
                    "autoCompleteUrl": "https://jira.example/search",
                },
            ],
            "10002": [],
        },
    )
    jira.users[project] = [
        {"accountId": f"acc-{project}-1", "name": f"ada-{project}", "displayName": f"Ada {project}", "active": True},
        {"accountId": f"acc-{project}-2", "name": f"bob-{project}", "displayName": f"Bob {project}", "active": True},
        {"accountId": f"acc-{project}-3", "name": f"cy-{project}", "displayName": f"Cy {project}", "active": False},
    ]
    jira.link_types = [
        {"id": "1", "name": "Blocks", "inward": "is blocked by", "outward": "blocks"}
    ]
    jira.issues[issue] = project
    jira.editmeta[issue] = {
        "summary": {"name": "Summary", "operations": ["set"], "schema": {"type": "string"}},
        "components": {
            "name": "Components",
            "operations": ["add", "set", "remove"],
            "schema": {"type": "array", "items": "component"},
            "allowedValues": [{"id": "1", "name": "API"}],
        },
    }
    jira.transitions[issue] = [
        {
            "id": "31",
            "name": "Done",
            "to": {"id": "10", "name": "Done"},
            "fields": {
                "resolution": {
                    "name": "Resolution",
                    "required": True,
                    "operations": ["set"],
                    "schema": {"type": "resolution"},
                    "allowedValues": [{"id": "1", "name": "Fixed"}],
                }
            },
        },
        {"id": "21", "name": "Start", "to": {"id": "3", "name": "In Progress"}, "fields": {}},
    ]
