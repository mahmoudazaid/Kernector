"""Sole CitationUrlPolicy implementation (ADR 0020 D4 / #697).

Canonicalizes absolute and Kernector-relative citation URIs, matches them
against workspace-scoped trusted origins, and rejects secret-bearing URLs
without echoing the rejected value.
"""

from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

from application.citations.url_policy import (
    CitationUrlDecision,
    CitationUrlPolicy,
    TrustedOrigin,
    TrustedOriginSet,
)

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_SECRET_PATTERN = re.compile(
    r"(?i)(?:"
    r"(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?token|"
    r"refresh[_-]?token|client[_-]?secret|private[_-]?key|session(?:id|_id)?|"
    r"auth(?:_?token)?|bearer|jwt|signed|credential)(?:[=:/]|$)"
    r"|/(?:oauth|session)/[^/]*token"
    r")"
)
_DEFAULT_PORTS = {"http": 80, "https": 443}
_ALLOWED_SCHEMES = frozenset({"http", "https"})


def parse_trusted_origin(absolute_url: str) -> TrustedOrigin | None:
    """Parse an absolute http(s) base URL into a canonical TrustedOrigin."""
    if not isinstance(absolute_url, str) or not absolute_url.strip():
        return None
    try:
        return _origin_from_absolute(absolute_url.strip())
    except _UrlReject:
        return None


class DefaultCitationUrlPolicy:
    """Composition-owned evaluator for citation URI disclosure."""

    def evaluate(
        self, uri: str, *, trusted_origins: TrustedOriginSet
    ) -> CitationUrlDecision:
        if not isinstance(uri, str) or not uri.strip():
            return CitationUrlDecision(allowed=False, reason="invalid_uri")
        value = uri.strip()
        if _CONTROL_CHARS.search(value):
            return CitationUrlDecision(allowed=False, reason="invalid_uri")
        if value.startswith("/"):
            return _evaluate_relative(value)
        return _evaluate_absolute(value, trusted_origins=trusted_origins)


def _evaluate_relative(value: str) -> CitationUrlDecision:
    if value.startswith("//") or "\\" in value:
        return CitationUrlDecision(allowed=False, reason="unsafe_relative")
    if "#" in value:
        return CitationUrlDecision(allowed=False, reason="unsafe_relative")
    path, sep, query = value.partition("?")
    if not path.startswith("/") or path.startswith("//"):
        return CitationUrlDecision(allowed=False, reason="unsafe_relative")
    try:
        decoded_path = unquote(path, errors="strict")
    except Exception:
        return CitationUrlDecision(allowed=False, reason="unsafe_relative")
    if (
        "\\" in decoded_path
        or "//" in decoded_path
        or _has_dot_dot_segment(decoded_path)
        or _CONTROL_CHARS.search(decoded_path)
    ):
        return CitationUrlDecision(allowed=False, reason="unsafe_relative")
    if sep:
        try:
            decoded_query = unquote(query, errors="strict")
        except Exception:
            return CitationUrlDecision(allowed=False, reason="unsafe_relative")
        if _CONTROL_CHARS.search(decoded_query) or "\\" in decoded_query:
            return CitationUrlDecision(allowed=False, reason="unsafe_relative")
        if _looks_secret_bearing(decoded_query) or _looks_secret_bearing(query):
            return CitationUrlDecision(allowed=False, reason="secret_bearing")
    if _looks_secret_bearing(decoded_path) or _looks_secret_bearing(path):
        return CitationUrlDecision(allowed=False, reason="secret_bearing")
    return CitationUrlDecision(allowed=True)


def _evaluate_absolute(
    value: str, *, trusted_origins: TrustedOriginSet
) -> CitationUrlDecision:
    try:
        parts = urlsplit(value)
    except Exception:
        return CitationUrlDecision(allowed=False, reason="invalid_uri")
    scheme = (parts.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        if scheme:
            return CitationUrlDecision(allowed=False, reason="disallowed_scheme")
        return CitationUrlDecision(allowed=False, reason="invalid_uri")
    if parts.username is not None or parts.password is not None or "@" in (
        parts.netloc or ""
    ):
        return CitationUrlDecision(allowed=False, reason="secret_bearing")
    try:
        origin = _origin_from_absolute(value)
    except _UrlReject as error:
        return CitationUrlDecision(allowed=False, reason=error.reason)
    secret_regions = (
        parts.path or "",
        parts.query or "",
        parts.fragment or "",
    )
    for region in secret_regions:
        try:
            decoded = unquote(region, errors="strict")
        except Exception:
            return CitationUrlDecision(allowed=False, reason="invalid_uri")
        if _looks_secret_bearing(region) or _looks_secret_bearing(decoded):
            return CitationUrlDecision(allowed=False, reason="secret_bearing")
    if origin not in trusted_origins:
        return CitationUrlDecision(allowed=False, reason="untrusted_origin")
    return CitationUrlDecision(allowed=True)


class _UrlReject(Exception):
    def __init__(self, reason: str) -> None:
        self.reason = reason


def _origin_from_absolute(value: str) -> TrustedOrigin:
    try:
        parts = urlsplit(value)
    except Exception as error:
        raise _UrlReject("invalid_uri") from error
    scheme = (parts.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise _UrlReject("disallowed_scheme" if scheme else "invalid_uri")
    hostname = parts.hostname
    if not hostname:
        raise _UrlReject("invalid_uri")
    if parts.username is not None or parts.password is not None:
        raise _UrlReject("secret_bearing")
    try:
        ascii_host = hostname.encode("idna").decode("ascii").lower()
    except Exception as error:
        raise _UrlReject("invalid_uri") from error
    port = parts.port
    default = _DEFAULT_PORTS[scheme]
    if port is not None and port == default:
        port = None
    return TrustedOrigin(scheme=scheme, hostname=ascii_host, port=port)


def _has_dot_dot_segment(path: str) -> bool:
    return any(segment == ".." for segment in path.split("/"))


def _looks_secret_bearing(text: str) -> bool:
    return bool(text) and _SECRET_PATTERN.search(text) is not None


def _assert_protocol() -> None:
    policy: CitationUrlPolicy = DefaultCitationUrlPolicy()
    _ = policy


_assert_protocol()
