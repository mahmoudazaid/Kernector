"""Connection URL normalize/validate for AI auto-detection (no provider pick)."""

from __future__ import annotations

import re

__all__ = [
    "ConnectionUrlError",
    "is_forbidden_metadata_host",
    "is_loopback_host",
    "normalize_connection_url",
    "origins_match",
    "validate_redirect_target",
]

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_METADATA_HOSTS = frozenset(
    {
        "169.254.169.254",
        "metadata.google.internal",
        "metadata",
    }
)


class ConnectionUrlError(ValueError):
    """Sanitized connection URL validation failure."""


def is_loopback_host(host: str) -> bool:
    return host.strip().lower().rstrip(".") in _LOOPBACK_HOSTS


def is_forbidden_metadata_host(host: str) -> bool:
    normalized = host.strip().lower().rstrip(".")
    if normalized in _METADATA_HOSTS:
        return True
    if normalized.endswith(".metadata.google.internal"):
        return True
    return False


def normalize_connection_url(raw: str) -> str:
    """Normalize and validate a user-supplied AI connection URL.

    Absolute http(s) only. No userinfo, query, or fragment. Plain HTTP is
    allowed only for loopback hosts (self-hosted Ollama policy). Cloud
    metadata endpoints are always rejected.
    """
    if not isinstance(raw, str):
        raise ConnectionUrlError("base_url is invalid")
    value = raw.strip()
    if not value or _CONTROL_CHARS.search(value) or len(value) > 2048:
        raise ConnectionUrlError("base_url is invalid")
    scheme, host, port, path = _split_absolute_http_url(value)
    if is_forbidden_metadata_host(host):
        raise ConnectionUrlError("base_url targets a forbidden metadata host")
    if scheme == "http" and not is_loopback_host(host):
        raise ConnectionUrlError("base_url must use https")
    return _join_http_url(scheme, host, port, path)


def origin_of(url: str) -> tuple[str, str, str | None]:
    scheme, host, port, _path = _split_absolute_http_url(url)
    return scheme, host, port


def origins_match(left: str, right: str) -> bool:
    try:
        return origin_of(left) == origin_of(right)
    except Exception:
        return False


def validate_redirect_target(original_url: str, location: str) -> str:
    """Revalidate a redirect Location against the original validated origin."""
    if not isinstance(location, str) or not location.strip():
        raise ConnectionUrlError("redirect target is invalid")
    candidate = location.strip()
    if candidate.startswith("/"):
        scheme, host, port, _path = _split_absolute_http_url(original_url)
        candidate = _join_http_url(scheme, host, port, candidate)
    normalized = normalize_connection_url(
        candidate.split("?", 1)[0].split("#", 1)[0]
    )
    if not origins_match(original_url, normalized):
        raise ConnectionUrlError("redirect target must stay on the same origin")
    return normalized


def _split_absolute_http_url(value: str) -> tuple[str, str, str | None, str]:
    """Return ``(scheme, host, port, path)`` without urllib."""
    if "://" not in value:
        raise ConnectionUrlError("base_url must be an absolute http(s) URL")
    scheme, remainder = value.split("://", 1)
    scheme = scheme.lower()
    if scheme not in {"http", "https"} or not remainder:
        raise ConnectionUrlError("base_url must be an absolute http(s) URL")
    if "?" in remainder or "#" in remainder:
        raise ConnectionUrlError("base_url must not include query or fragment")
    if "/" in remainder:
        authority, path = remainder.split("/", 1)
        path = f"/{path}"
    else:
        authority, path = remainder, ""
    if not authority:
        raise ConnectionUrlError("base_url must be an absolute http(s) URL")
    if "@" in authority:
        raise ConnectionUrlError("base_url must not embed credentials")
    host: str
    port: str | None = None
    if authority.startswith("["):
        end = authority.find("]")
        if end < 0:
            raise ConnectionUrlError("base_url must be an absolute http(s) URL")
        host = authority[1:end].lower()
        rest = authority[end + 1 :]
        if rest.startswith(":"):
            port = rest[1:]
        elif rest:
            raise ConnectionUrlError("base_url must be an absolute http(s) URL")
    elif ":" in authority:
        host, port = authority.rsplit(":", 1)
        host = host.lower()
    else:
        host = authority.lower()
    if not host:
        raise ConnectionUrlError("base_url must be an absolute http(s) URL")
    if port is not None and (not port.isdigit() or not port):
        raise ConnectionUrlError("base_url is invalid")
    return scheme, host, port, path


def _join_http_url(scheme: str, host: str, port: str | None, path: str) -> str:
    if ":" in host and not host.startswith("["):
        # IPv6 literals must stay bracketed in the authority.
        authority = f"[{host}]"
    else:
        authority = host
    if port:
        authority = f"{authority}:{port}"
    return f"{scheme}://{authority}{path}"
