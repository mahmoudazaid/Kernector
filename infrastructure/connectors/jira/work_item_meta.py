"""Read-only Jira work-item metadata reader for Cloud and Data Center (#410).

One reader serves both editions over a ``get_json`` client: the REST shapes for
issue types, createmeta, editmeta, transitions and link types are shared, and
the few differences (token paging, assignable-user search parameter) are
selected by ``edition``. Paging goes through :mod:`meta_paging`, so incomplete
listings raise instead of returning partial data.

Nothing here is provider-neutral on purpose: the composition adapter maps these
Jira-shaped values to the neutral application contract.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import quote

from domain.errors import ConnectorError
from infrastructure.connectors.jira.meta_fields import (
    MetaField,
    mapping,
    parse_create_fields,
    parse_edit_fields,
)
from infrastructure.connectors.jira.meta_paging import (
    PAGE_SIZE,
    paged_array,
    paged_createmeta,
    paged_values,
)

Edition = Literal["cloud", "data_center"]

MAX_ASSIGNABLE_USERS = 200
# Cloud assignable search filters each startAt/maxResults window after the
# fact (Atlassian caps the searchable window at 1,000 users). Scan every
# window through that ceiling so an empty/short page is never mistaken for
# the end of the listing.
_USER_PAGE_SIZE = 50
CLOUD_ASSIGNABLE_WINDOW_CAP = 1000
_USER_MAX_PAGES = CLOUD_ASSIGNABLE_WINDOW_CAP // _USER_PAGE_SIZE
_MSG_FAILED = "The Jira request failed."


class JiraReadClient(Protocol):
    """Minimal read-only client: GET a path under the edition's REST base."""

    def get_json(
        self, path: str, *, params: Mapping[str, str] | None = None
    ) -> object: ...


@dataclass(frozen=True, slots=True)
class IssueTypeMeta:
    type_id: str
    name: str
    subtask: bool = False
    description: str | None = None


@dataclass(frozen=True, slots=True)
class ComponentMeta:
    component_id: str
    name: str
    description: str | None = None


@dataclass(frozen=True, slots=True)
class LinkTypeMeta:
    type_id: str
    name: str
    inward: str | None = None
    outward: str | None = None


@dataclass(frozen=True, slots=True)
class TransitionMeta:
    transition_id: str
    name: str
    target_id: str | None
    target_name: str | None
    fields: tuple[MetaField, ...] = ()


@dataclass(frozen=True, slots=True)
class UserMeta:
    user_ref: str
    display_name: str
    active: bool = True


class JiraWorkItemMetaReader:
    """Metadata reads for one Jira site, bound to a ready client."""

    def __init__(self, client: JiraReadClient, edition: Edition) -> None:
        self._client = client
        self._edition = edition

    def issue_types(self, project_key: str) -> tuple[IssueTypeMeta, ...]:
        entries = self._paged(
            f"/issue/createmeta/{_seg(project_key)}/issuetypes",
            cloud_keys=("issueTypes",),
        )
        types: list[IssueTypeMeta] = []
        for entry in entries:
            type_id, name = _text(entry.get("id")), _text(entry.get("name"))
            if type_id is None or name is None:
                continue
            types.append(
                IssueTypeMeta(
                    type_id=type_id,
                    name=name,
                    subtask=entry.get("subtask") is True,
                    description=_text(entry.get("description")),
                )
            )
        return tuple(types)

    def components(self, project_key: str) -> tuple[ComponentMeta, ...]:
        payload = self._get(f"/project/{_seg(project_key)}/components")
        if not isinstance(payload, list):
            raise ConnectorError(_MSG_FAILED)
        found: list[ComponentMeta] = []
        for entry in payload:
            component_id, name = _text(mapping(entry).get("id")), _text(mapping(entry).get("name"))
            if component_id is not None and name is not None:
                found.append(
                    ComponentMeta(component_id, name, _text(mapping(entry).get("description")))
                )
        return tuple(found)

    def link_types(self) -> tuple[LinkTypeMeta, ...]:
        payload = self._get("/issueLinkType")
        entries = mapping(payload).get("issueLinkTypes")
        if not isinstance(entries, list):
            raise ConnectorError(_MSG_FAILED)
        found: list[LinkTypeMeta] = []
        for entry in entries:
            meta = mapping(entry)
            type_id, name = _text(meta.get("id")), _text(meta.get("name"))
            if type_id is not None and name is not None:
                found.append(
                    LinkTypeMeta(type_id, name, _text(meta.get("inward")), _text(meta.get("outward")))
                )
        return tuple(found)

    def create_fields(self, project_key: str, issue_type_id: str) -> tuple[MetaField, ...]:
        entries = self._paged(
            f"/issue/createmeta/{_seg(project_key)}/issuetypes/{_seg(issue_type_id)}",
            cloud_keys=("fields", "results"),
        )
        return parse_create_fields(entries)

    def edit_fields(self, issue_key: str) -> tuple[MetaField, ...]:
        payload = self._get(f"/issue/{_seg(issue_key)}/editmeta")
        fields = mapping(payload).get("fields")
        if not isinstance(fields, Mapping):
            raise ConnectorError(_MSG_FAILED)
        return parse_edit_fields(fields)

    def transitions(self, issue_key: str) -> tuple[TransitionMeta, ...]:
        payload = self._get(
            f"/issue/{_seg(issue_key)}/transitions",
            {"expand": "transitions.fields"},
        )
        entries = mapping(payload).get("transitions")
        if not isinstance(entries, list):
            raise ConnectorError(_MSG_FAILED)
        found: list[TransitionMeta] = []
        for entry in entries:
            meta = mapping(entry)
            transition_id, name = _text(meta.get("id")), _text(meta.get("name"))
            if transition_id is None or name is None:
                continue
            target = mapping(meta.get("to"))
            found.append(
                TransitionMeta(
                    transition_id=transition_id,
                    name=name,
                    target_id=_text(target.get("id")),
                    target_name=_text(target.get("name")),
                    fields=parse_edit_fields(mapping(meta.get("fields"))),
                )
            )
        return tuple(found)

    def owning_project(self, issue_key: str) -> str:
        payload = self._get(f"/issue/{_seg(issue_key)}", {"fields": "project"})
        project = mapping(mapping(mapping(payload).get("fields")).get("project"))
        key = _text(project.get("key"))
        if key is None:
            raise ConnectorError(_MSG_FAILED)
        return key

    def assignable_users(
        self,
        *,
        project_key: str | None = None,
        issue_key: str | None = None,
        search: str | None = None,
    ) -> tuple[tuple[UserMeta, ...], bool]:
        """Project- or issue-scoped assignable users; ``(users, truncated)``.

        Exactly one of ``project_key`` / ``issue_key`` scopes the query, so
        results are never workspace-wide.
        """
        if (project_key is None) == (issue_key is None):
            raise ConnectorError(_MSG_FAILED)
        scope: dict[str, str] = (
            {"project": project_key} if project_key is not None else {"issueKey": str(issue_key)}
        )
        term = (search or "").strip()
        if self._edition == "cloud":
            # Cloud always requires ``query`` (empty string is allowed).
            scope["query"] = term
        else:
            scope["username"] = term or "."

        cloud = self._edition == "cloud"
        entries, truncated = paged_array(
            lambda page: self._get("/user/assignable/search", {**scope, **page}),
            page_size=_USER_PAGE_SIZE,
            max_pages=_USER_MAX_PAGES,
            max_items=MAX_ASSIGNABLE_USERS,
            # Cloud filters assignable users after the window, so short/empty
            # pages are inconclusive; scan every window through the 1,000-user
            # ceiling and mark truncated unless that ceiling was reached.
            stop_on_short_page=not cloud,
            window_cap=CLOUD_ASSIGNABLE_WINDOW_CAP if cloud else None,
            failed_message=_MSG_FAILED,
        )
        users: list[UserMeta] = []
        for entry in entries:
            ref = _text(entry.get("accountId")) or _text(entry.get("name")) or _text(entry.get("key"))
            display = _text(entry.get("displayName")) or ref
            if ref is not None and display is not None:
                users.append(UserMeta(ref, display, entry.get("active") is not False))
        return tuple(users), truncated

    def _paged(
        self, path: str, *, cloud_keys: tuple[str, ...]
    ) -> list[Mapping[str, object]]:
        def request(params: Mapping[str, str]) -> object:
            return self._get(path, params)

        if self._edition == "cloud":
            return paged_createmeta(
                request,
                items_keys=cloud_keys,
                page_size=PAGE_SIZE,
                failed_message=_MSG_FAILED,
            )
        return paged_values(
            request,
            page_size=PAGE_SIZE,
            failed_message=_MSG_FAILED,
        )

    def _get(self, path: str, params: Mapping[str, str] | None = None) -> object:
        return self._client.get_json(path, params=params)


def _seg(value: str) -> str:
    return quote(value, safe="")


def _text(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    return value.strip() if isinstance(value, str) and value.strip() else None
