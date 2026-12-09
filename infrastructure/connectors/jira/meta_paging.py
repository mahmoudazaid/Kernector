"""Bounded, fail-closed paging for Jira metadata endpoints (#410).

Shared by Xray Server discovery and work-item configuration discovery. A page
sequence that cannot be proven complete never returns a partial list: it raises
``ConnectorUnavailableError`` so callers cannot mistake it for an empty result.

Termination rules (Data Center ``startAt`` / ``maxResults``):

* ``isLast`` is true, or absent: the sequence is complete.
* An empty page that is not terminal fails closed.
* Exhausting the page budget fails closed.

Cloud createmeta uses ``issueTypes`` / ``fields`` (optional ``results`` alias)
with ``startAt`` / ``total`` — see :func:`paged_createmeta`. Cloud may also
answer other listings with ``nextPageToken`` (``allow_tokens=True``): a token
that is repeated, or a non-terminal page without a token once token paging
started, fails closed.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from domain.errors import ConnectorError, ConnectorUnavailableError

PAGE_SIZE = 100
MAX_PAGES = 20
DEFAULT_FAILED_MESSAGE = "The Jira request failed."
DEFAULT_UNAVAILABLE_MESSAGE = "Jira is temporarily unavailable."

PageRequest = Callable[[Mapping[str, str]], object]


def paged_values(
    request: PageRequest,
    *,
    page_size: int = PAGE_SIZE,
    max_pages: int = MAX_PAGES,
    allow_tokens: bool = False,
    failed_message: str = DEFAULT_FAILED_MESSAGE,
    unavailable_message: str = DEFAULT_UNAVAILABLE_MESSAGE,
) -> list[Mapping[str, object]]:
    """Collect every ``values`` entry of a paged Jira listing.

    Args:
        request: Performs one GET with the supplied query parameters and
            returns the decoded JSON body.
        page_size: ``maxResults`` sent with each request.
        max_pages: Page budget; exceeding it fails closed.
        allow_tokens: Follow ``nextPageToken`` (Cloud) when the server sends one.
        failed_message: Message for a malformed body.
        unavailable_message: Message for an incomplete page sequence.

    Raises:
        ConnectorError: A page was not an object or ``values`` was not a list.
        ConnectorUnavailableError: The sequence could not be proven complete.
    """
    values: list[Mapping[str, object]] = []
    start_at = 0
    token: str | None = None
    seen_tokens: set[str] = set()
    for _ in range(max_pages):
        params: dict[str, str] = {"maxResults": str(page_size)}
        if token is None:
            params["startAt"] = str(start_at)
        else:
            params["nextPageToken"] = token
        payload = request(params)
        if not isinstance(payload, Mapping):
            raise ConnectorError(failed_message)
        page = payload.get("values")
        if not isinstance(page, list):
            raise ConnectorError(failed_message)
        values.extend(v for v in page if isinstance(v, Mapping))
        if payload.get("isLast", True) is True:
            return values
        next_token = payload.get("nextPageToken") if allow_tokens else None
        if isinstance(next_token, str) and next_token:
            if next_token in seen_tokens or not page:
                break
            seen_tokens.add(next_token)
            token = next_token
            continue
        if token is not None or not page:
            break
        start_at += len(page)
    raise ConnectorUnavailableError(unavailable_message)


def paged_createmeta(
    request: PageRequest,
    *,
    items_keys: Sequence[str],
    page_size: int = PAGE_SIZE,
    max_pages: int = MAX_PAGES,
    failed_message: str = DEFAULT_FAILED_MESSAGE,
    unavailable_message: str = DEFAULT_UNAVAILABLE_MESSAGE,
) -> list[Mapping[str, object]]:
    """Collect Cloud createmeta pages keyed by ``issueTypes`` or ``fields``.

    Cloud returns ``startAt`` / ``maxResults`` / ``total`` and the items under
    ``issueTypes`` (type listing) or ``fields`` / ``results`` (per-type fields).
    There is no ``values`` / ``isLast`` / ``nextPageToken`` on these endpoints.

    Raises:
        ConnectorError: Malformed body or missing items list / total.
        ConnectorUnavailableError: Empty non-terminal page or budget exhaustion.
    """
    values: list[Mapping[str, object]] = []
    start_at = 0
    for _ in range(max_pages):
        payload = request({"startAt": str(start_at), "maxResults": str(page_size)})
        if not isinstance(payload, Mapping):
            raise ConnectorError(failed_message)
        page: list[object] | None = None
        for key in items_keys:
            candidate = payload.get(key)
            if isinstance(candidate, list):
                page = candidate
                break
        if page is None:
            raise ConnectorError(failed_message)
        total = payload.get("total")
        if not isinstance(total, int) or total < 0:
            raise ConnectorError(failed_message)
        values.extend(v for v in page if isinstance(v, Mapping))
        if start_at + len(page) >= total:
            return values
        if not page:
            raise ConnectorUnavailableError(unavailable_message)
        # Prefer the server's applied window so a lowered maxResults cannot skip
        # rows (common when a gateway or fixture caps below the requested size).
        applied = payload.get("maxResults")
        step = applied if isinstance(applied, int) and applied > 0 else len(page)
        if step <= 0:
            raise ConnectorUnavailableError(unavailable_message)
        start_at += step
    raise ConnectorUnavailableError(unavailable_message)


def paged_array(
    request: PageRequest,
    *,
    page_size: int = PAGE_SIZE,
    max_pages: int = MAX_PAGES,
    max_items: int | None = None,
    stop_on_short_page: bool = True,
    window_cap: int | None = None,
    failed_message: str = DEFAULT_FAILED_MESSAGE,
) -> tuple[list[Mapping[str, object]], bool]:
    """Collect a bare-array listing paged by ``startAt`` / ``maxResults``.

    Data Center listings (for example assignable users) carry no ``isLast``
    marker: a page shorter than ``page_size`` ends the sequence. Cloud
    assignable search filters each ``startAt``/``maxResults`` window after
    the fact, so a short or empty page is inconclusive — callers pass
    ``stop_on_short_page=False`` and advance by ``page_size`` through every
    window until ``window_cap`` (Atlassian's 1,000-user search ceiling) or
    the page budget.

    Hitting the page or item budget while more results may remain is reported
    as ``truncated=True``; it is a bounded search result, never an unmarked
    partial one. Completing a full ``window_cap`` scan reports
    ``truncated=False``.

    Returns:
        The collected entries and whether the budget truncated the listing.

    Raises:
        ConnectorError: A page was not a list.
    """
    items: list[Mapping[str, object]] = []
    start_at = 0
    for _ in range(max_pages):
        payload = request({"startAt": str(start_at), "maxResults": str(page_size)})
        if not isinstance(payload, list):
            raise ConnectorError(failed_message)
        entries = [v for v in payload if isinstance(v, Mapping)]
        items.extend(entries)
        if max_items is not None and len(items) >= max_items:
            # Filter-window mode cannot infer "no more users" from page length.
            more = True if not stop_on_short_page else (
                len(items) > max_items or len(payload) >= page_size
            )
            return items[:max_items], more
        if stop_on_short_page:
            if len(payload) < page_size:
                return items, False
            start_at += len(payload)
            continue
        start_at += page_size
        if window_cap is not None and start_at >= window_cap:
            return items, False
    return items, True
