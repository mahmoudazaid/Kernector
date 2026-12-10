"""Jira REST client boundary shared by Cloud and Data Center.

:class:`JiraClient` is provider-neutral. :class:`HttpJiraClient` is the Jira Cloud
implementation (OAuth 2.0 3LO through ``api.atlassian.com``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote

from domain.errors import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorNetworkError,
    ConnectorNotFoundError,
    ConnectorProtocolError,
    ConnectorTimeoutError,
    ConnectorUnavailableError,
)
from infrastructure.connectors.jira.errors import JiraPaginationError, JiraRateLimitError

_MSG_AUTH = "Jira rejected the connector credentials or permissions."
_MSG_NOT_FOUND = "The Jira resource was not found."
_MSG_TIMEOUT = "The Jira request timed out."
_MSG_NETWORK = "The Jira network request failed."
_MSG_UNAVAILABLE = "Jira is temporarily unavailable."
_MSG_REQUEST_FAILED = "The Jira request failed."
_MSG_PROTOCOL = "Jira returned a non-API response."
_API_BASE = "https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/3"


@dataclass(frozen=True, slots=True)
class JiraIssuePage:
    """One page of issue search results.

    ``next_page_token`` is opaque to consumers. ``total`` is the server-reported
    match count when the deployment provides one (Data Center), else ``None``.
    """

    issues: Sequence[Mapping[str, object]]
    next_page_token: str | None
    is_last: bool
    total: int | None = None


@dataclass(frozen=True, slots=True)
class JiraProject:
    """A Jira project visible to the connector credentials."""

    key: str
    name: str


@dataclass(frozen=True, slots=True)
class JiraProjectPage:
    """One page of visible projects for the Hub picker."""

    items: tuple[JiraProject, ...]
    is_last: bool
    next_start_at: int | None


class JiraClient(Protocol):
    """Read-only Jira operations used by the connector and picker."""

    def search_issues(
        self,
        jql: str,
        fields: Sequence[str],
        page_size: int,
        next_page_token: str | None,
    ) -> JiraIssuePage: ...

    def list_projects(self, *, start_at: int, max_results: int) -> JiraProjectPage: ...

    def get_project(self, key: str) -> JiraProject: ...


class HttpJiraClient:
    """httpx implementation of :class:`JiraClient` for one Jira Cloud site."""

    def __init__(
        self,
        access_token: str,
        cloud_id: str,
        *,
        timeout: float = 30.0,
        transport: object | None = None,
    ) -> None:
        import httpx

        self._httpx = httpx
        self._client = httpx.Client(
            base_url=_API_BASE.format(cloud_id=cloud_id),
            timeout=timeout,
            transport=transport,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {access_token}",
                "User-Agent": "kernector-jira-connector",
            },
        )

    def __repr__(self) -> str:
        return "HttpJiraClient(access_token='***')"

    def search_issues(
        self,
        jql: str,
        fields: Sequence[str],
        page_size: int,
        next_page_token: str | None,
    ) -> JiraIssuePage:
        body: dict[str, object] = {
            "jql": jql,
            "fields": list(fields),
            "maxResults": page_size,
        }
        if next_page_token is not None:
            body["nextPageToken"] = next_page_token
        payload = self._request_json("POST", "/search/jql", json=body)
        issues = payload.get("issues")
        if not isinstance(issues, list):
            raise JiraPaginationError()
        token = payload.get("nextPageToken")
        return JiraIssuePage(
            issues=issues,
            next_page_token=token if isinstance(token, str) and token else None,
            is_last=payload.get("isLast") is True,
        )

    def list_projects(self, *, start_at: int, max_results: int) -> JiraProjectPage:
        payload = self._request_json(
            "GET",
            "/project/search",
            params={"startAt": start_at, "maxResults": max_results, "orderBy": "key"},
        )
        values = payload.get("values")
        if not isinstance(values, list) or payload.get("startAt") != start_at:
            raise JiraPaginationError()
        items = tuple(parse_project(value) for value in values)
        is_last = payload.get("isLast") is True
        if is_last:
            return JiraProjectPage(items=items, is_last=True, next_start_at=None)
        if not items:
            raise JiraPaginationError()
        return JiraProjectPage(
            items=items, is_last=False, next_start_at=start_at + len(items)
        )

    def get_project(self, key: str) -> JiraProject:
        return parse_project(self._request_json("GET", f"/project/{quote(key, safe='')}"))

    def get_issue(self, key: str, fields: Sequence[str]) -> Mapping[str, object]:
        """Return one Cloud issue payload for the requested field ids.

        Args:
            key (str): Issue key, for example ``FD-2``.
            fields (Sequence[str]): Field ids to request.

        Returns:
            Mapping[str, object]: The REST issue object.

        Raises:
            ConnectorError: The HTTP call failed or the body was not an object.
        """
        return self._request_json(
            "GET",
            f"/issue/{quote(key, safe='')}",
            params={"fields": ",".join(fields)},
        )

    def get_json(
        self, path: str, *, params: Mapping[str, str] | None = None
    ) -> object:
        """GET ``path`` under the Cloud REST base and return the decoded JSON body.

        Read-only escape hatch for metadata endpoints; failures use the same
        secret-free mapping as every other call.
        """
        try:
            response = self._client.request("GET", path, params=params)
            return _decode_json_response(response, self._httpx)
        except Exception as error:
            raise map_httpx_error(error, self._httpx) from None

    def _request_json(
        self,
        method: str,
        path: str,
        **kwargs: object,
    ) -> Mapping[str, object]:
        try:
            response = self._client.request(method, path, **kwargs)
            payload = _decode_json_response(response, self._httpx)
        except Exception as error:
            raise map_httpx_error(error, self._httpx) from None
        if not isinstance(payload, Mapping):
            raise ConnectorProtocolError(_MSG_PROTOCOL)
        return payload


def _decode_json_response(response: object, httpx_module: object) -> object:
    """Raise for status/redirects, then decode JSON without leaking bodies."""
    status = int(getattr(response, "status_code"))
    if 300 <= status < 400:
        raise ConnectorProtocolError(_MSG_PROTOCOL)
    getattr(response, "raise_for_status")()
    try:
        return getattr(response, "json")()
    except ValueError as error:
        raise ConnectorProtocolError(_MSG_PROTOCOL) from error


def parse_project(raw: object) -> JiraProject:
    if not isinstance(raw, Mapping):
        raise ConnectorError(_MSG_REQUEST_FAILED)
    key = raw.get("key")
    name = raw.get("name")
    if not isinstance(key, str) or not key or not isinstance(name, str):
        raise ConnectorError(_MSG_REQUEST_FAILED)
    return JiraProject(key=key, name=name)


# Same bound as presentation: reject absurd Retry-After digit strings.
_MAX_RETRY_AFTER_SECONDS = 7 * 24 * 60 * 60


def _retry_after(raw: str | None) -> int | None:
    if raw is None or not raw.strip().isdigit():
        return None
    value = int(raw.strip())
    if value <= 0 or value > _MAX_RETRY_AFTER_SECONDS:
        return None
    return value


def map_httpx_error(error: BaseException, httpx_module: object) -> ConnectorError:
    http_status_error = getattr(httpx_module, "HTTPStatusError")
    request_error = getattr(httpx_module, "RequestError")
    timeout_error = getattr(httpx_module, "TimeoutException")
    if isinstance(error, http_status_error):
        status = int(error.response.status_code)
        if status in {401, 403}:
            return ConnectorAuthError(_MSG_AUTH)
        if status == 404:
            return ConnectorNotFoundError(_MSG_NOT_FOUND)
        if status == 429:
            return JiraRateLimitError(_retry_after(error.response.headers.get("Retry-After")))
        if 300 <= status < 400:
            return ConnectorProtocolError(_MSG_PROTOCOL)
        if status >= 500:
            return ConnectorUnavailableError(_MSG_UNAVAILABLE)
        return ConnectorError(_MSG_REQUEST_FAILED)
    if isinstance(error, timeout_error):
        return ConnectorTimeoutError(_MSG_TIMEOUT)
    if isinstance(error, request_error):
        return ConnectorNetworkError(_MSG_NETWORK)
    if isinstance(error, ConnectorError):
        return error
    if isinstance(error, ValueError):
        return ConnectorProtocolError(_MSG_PROTOCOL)
    return ConnectorError(_MSG_REQUEST_FAILED)
