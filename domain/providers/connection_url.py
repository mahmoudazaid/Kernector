"""Connection URL normalize/validate for AI auto-detection (no provider pick)."""

from __future__ import annotations

import re
from urllib.parse import urlparse, urlunparse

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
    if "://" not in value:
        raise ConnectionUrlError("base_url must be an absolute http(s) URL")
    parsed = urlparse(value)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise ConnectionUrlError("base_url must use http or https")
    if parsed.username is not None or parsed.password is not None:
        raise ConnectionUrlError("base_url must not embed credentials")
    if parsed.query or parsed.fragment:
        raise ConnectionUrlError("base_url must not include query or fragment")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ConnectionUrlError("base_url must be an absolute http(s) URL")
    if is_forbidden_metadata_host(host):
        raise ConnectionUrlError("base_url targets a forbidden metadata host")
    if scheme == "http" and not is_loopback_host(host):
        raise ConnectionUrlError("base_url must use https")
    # Rebuild without normalizing path aggressively; keep user path.
    netloc = parsed.netloc.lower() if parsed.netloc else host
    return urlunparse((scheme, netloc, parsed.path or "", "", "", ""))


def origin_of(url: str) -> tuple[str, str, int | None]:
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    return scheme, host, parsed.port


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
        base = urlparse(original_url)
        candidate = urlunparse(
            (base.scheme, base.netloc, candidate, "", "", "")
        )
    normalized = normalize_connection_url(
        candidate.split("?", 1)[0].split("#", 1)[0]
    )
    if not origins_match(original_url, normalized):
        raise ConnectionUrlError("redirect target must stay on the same origin")
    return normalized
