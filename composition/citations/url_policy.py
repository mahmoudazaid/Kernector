"""Sole CitationUrlPolicy implementation (ADR 0020 D4 / #697).

Canonicalizes absolute and Kernector-relative citation URIs, matches them
against workspace-scoped trusted origins, and rejects secret-bearing URLs
without echoing the rejected value.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, unquote, urlsplit

from application.citations.url_policy import (
    CitationUrlDecision,
    CitationUrlPolicy,
    TrustedOrigin,
    TrustedOriginSet,
)

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_DEFAULT_PORTS = {"http": 80, "https": 443}
_ALLOWED_SCHEMES = frozenset({"http", "https"})
# Kernector-hosted relative citation routes only (D4 / #697 AC 7).
# Expand when #701/#702 land additional preview surfaces.
_ALLOWED_RELATIVE_PREFIXES: tuple[str, ...] = (
    "/citations/",
    "/hub/",
)
_SECRET_PARAM_KEYS = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "secret",
        "token",
        "api_key",
        "apikey",
        "access_token",
        "accesstoken",
        "refresh_token",
        "refreshtoken",
        "client_secret",
        "clientsecret",
        "private_key",
        "privatekey",
        "session",
        "sessionid",
        "session_id",
        "auth",
        "auth_token",
        "authtoken",
        "bearer",
        "jwt",
        "signed",
        "credential",
        "credentials",
    }
)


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
    if not _is_allowed_relative_path(decoded_path):
        return CitationUrlDecision(allowed=False, reason="unsafe_relative")
    if sep:
        try:
            decoded_query = unquote(query, errors="strict")
        except Exception:
            return CitationUrlDecision(allowed=False, reason="unsafe_relative")
        if _CONTROL_CHARS.search(decoded_query) or "\\" in decoded_query:
            return CitationUrlDecision(allowed=False, reason="unsafe_relative")
        if _looks_secret_bearing_params(query) or _looks_secret_bearing_params(
            decoded_query
        ):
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
    for region in (parts.query or "", parts.fragment or ""):
        try:
            decoded = unquote(region, errors="strict")
        except Exception:
            return CitationUrlDecision(allowed=False, reason="invalid_uri")
        if _looks_secret_bearing_params(region) or _looks_secret_bearing_params(
            decoded
        ):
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
    try:
        port = parts.port
    except ValueError as error:
        raise _UrlReject("invalid_uri") from error
    default = _DEFAULT_PORTS[scheme]
    if port is not None and port == default:
        port = None
    return TrustedOrigin(scheme=scheme, hostname=ascii_host, port=port)


def _has_dot_dot_segment(path: str) -> bool:
    return any(segment == ".." for segment in path.split("/"))


def _is_allowed_relative_path(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in _ALLOWED_RELATIVE_PREFIXES)


def _normalize_param_key(key: str) -> str:
    return key.lower().replace("-", "_")


def _looks_secret_bearing_params(text: str) -> bool:
    """True when query/fragment param *names* look credential-bearing.

    Path segments are never inspected — legitimate repo paths such as
    ``domain/auth/`` or ``src/oauth/`` must remain disclosable.
    """
    if not text:
        return False
    for key, _value in parse_qsl(text, keep_blank_values=True):
        if _normalize_param_key(key) in _SECRET_PARAM_KEYS:
            return True
    return False


def _assert_protocol() -> None:
    policy: CitationUrlPolicy = DefaultCitationUrlPolicy()
    _ = policy


_assert_protocol()
