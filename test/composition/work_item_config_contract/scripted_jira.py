"""Path-routed fake Jira metadata server shared by the Cloud and DC harnesses (#410).

Implements ``get_json`` like the real clients, so the production reader, paging,
adapter, authorizer, and use case all run; only HTTP is replaced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal
from urllib.parse import unquote

from domain.errors import ConnectorNotFoundError

Broken = Literal["empty_non_terminal", "endless"] | None


class ScriptedJira:
    """One fake Jira site. Edition changes paging markers and user-search params."""

    def __init__(self, edition: Literal["cloud", "data_center"], *, page_size: int = 2) -> None:
        self.edition = edition
        self.page_size = page_size
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.projects: dict[str, dict[str, object]] = {}
        self.issues: dict[str, str] = {}
        self.editmeta: dict[str, dict[str, object]] = {}
        self.transitions: dict[str, list[dict[str, object]]] = {}
        self.users: dict[str, list[dict[str, object]]] = {}
        self.link_types: list[dict[str, object]] | None = []
        self.failures: list[tuple[str, Exception]] = []
        self.broken: Broken = None

    # -- scripting -----------------------------------------------------
    def add_project(
        self,
        key: str,
        *,
        types: list[dict[str, object]],
        components: list[dict[str, object]] | None = None,
        fields: Mapping[str, list[dict[str, object]]] | None = None,
    ) -> None:
        self.projects[key] = {
            "types": types,
            "components": components if components is not None else [],
            "fields": dict(fields or {}),
        }

    def fail(self, path_part: str, error: Exception) -> None:
        """Persistently raise ``error`` for any request whose path contains ``path_part``."""
        self.failures.append((path_part, error))

    def paths(self) -> list[str]:
        return [path for path, _ in self.calls]

    def metadata_paths(self) -> list[str]:
        return [p for p in self.paths() if "createmeta" in p or "editmeta" in p or "transitions" in p]

    # -- client surface ------------------------------------------------
    def get_json(self, path: str, *, params: Mapping[str, str] | None = None) -> object:
        query = dict(params or {})
        self.calls.append((path, query))
        for part, error in self.failures:
            if part in path:
                raise error
        segments = [unquote(s) for s in path.strip("/").split("/")]
        if segments[:2] == ["issue", "createmeta"]:
            return self._createmeta(segments[2:], query)
        if segments[0] == "project" and segments[2:] == ["components"]:
            return self._components(segments[1])
        if segments == ["issueLinkType"]:
            if self.link_types is None:
                raise ConnectorNotFoundError("issue linking disabled")
            return {"issueLinkTypes": self.link_types}
        if segments == ["user", "assignable", "search"]:
            return self._users(query)
        if segments[0] == "issue" and len(segments) == 3 and segments[2] == "editmeta":
            self._issue(segments[1])
            return {"fields": self.editmeta.get(segments[1], {})}
        if segments[0] == "issue" and len(segments) == 3 and segments[2] == "transitions":
            self._issue(segments[1])
            return {"transitions": self.transitions.get(segments[1], [])}
        if segments[0] == "issue" and len(segments) == 2:
            project = self._issue(segments[1])
            return {"key": segments[1], "fields": {"project": {"key": project}}}
        raise AssertionError(f"unscripted Jira path {path}")

    # -- routes --------------------------------------------------------
    def _issue(self, key: str) -> str:
        if key not in self.issues:
            raise ConnectorNotFoundError("missing issue")
        return self.issues[key]

    def _project(self, key: str) -> dict[str, object]:
        if key not in self.projects:
            raise ConnectorNotFoundError("missing project")
        return self.projects[key]

    def _components(self, key: str) -> list[dict[str, object]]:
        return list(self._project(key)["components"])  # type: ignore[arg-type]

    def _createmeta(self, rest: list[str], query: dict[str, str]) -> object:
        project = self._project(rest[0])
        if len(rest) == 2 and rest[1] == "issuetypes":
            return self._page(list(project["types"]), query, items_key="issueTypes")  # type: ignore[arg-type]
        if len(rest) == 3 and rest[1] == "issuetypes":
            fields = project["fields"].get(rest[2])  # type: ignore[union-attr]
            if fields is None:
                raise ConnectorNotFoundError("missing type")
            return self._page(list(fields), query, items_key="fields")
        raise AssertionError(f"unscripted createmeta path {rest}")

    def _page(
        self, values: list[dict[str, object]], query: dict[str, str], *, items_key: str
    ) -> object:
        if self.broken == "empty_non_terminal":
            if self.edition == "cloud":
                return {
                    items_key: [],
                    "startAt": 0,
                    "maxResults": self.page_size,
                    "total": 1,
                }
            return {"values": [], "isLast": False}
        if self.broken == "endless":
            if self.edition == "cloud":
                start = int(query.get("startAt", "0"))
                return {
                    items_key: [{"id": "x", "name": "x"}],
                    "startAt": start,
                    "maxResults": self.page_size,
                    "total": 10**9,
                }
            return {"values": [{"id": "x", "name": "x"}], "isLast": False}
        start = int(query.get("startAt", "0"))
        size = min(int(query.get("maxResults", "50")), self.page_size)
        chunk = values[start : start + size]
        if self.edition == "cloud":
            return {
                items_key: chunk,
                "startAt": start,
                "maxResults": size,
                "total": len(values),
            }
        is_last = start + len(chunk) >= len(values)
        return {"values": chunk, "isLast": is_last, "startAt": start}

    def _users(self, query: dict[str, str]) -> list[dict[str, object]]:
        project = query.get("project")
        assert project is not None, "assignable users must be project-scoped"
        if self.edition == "cloud":
            assert "query" in query, "Cloud assignable search always sends query"
            term = query["query"]
        else:
            term = query.get("username") or ""
        users = [
            u
            for u in self.users.get(project, [])
            if term in ("", ".") or term.lower() in str(u["displayName"]).lower()
        ]
        start = int(query.get("startAt", "0"))
        size = int(query.get("maxResults", "50"))
        return users[start : start + size]
