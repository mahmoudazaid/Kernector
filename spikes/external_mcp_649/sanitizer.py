"""Sanitize external MCP evidence; strip secrets and credential-like values."""

from __future__ import annotations

import re
from typing import Any

# Key names that almost always hold credentials (avoid matching author, tokenType).
_SECRET_KEY_RE = re.compile(
    r"(^|_)(password|passwd|secret|api[_-]?key|authorization|credential|"
    r"bearer|cookie|private[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"client[_-]?secret|(?<![a-z])token(?![a-z]))(_|$)",
    re.IGNORECASE,
)

_SECRET_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\bbearer\s+[a-z0-9._\-+=/]{8,}"),
    re.compile(r"(?i)\bbasic\s+[a-z0-9+/=]{8,}"),
    re.compile(r"\bATATT[A-Za-z0-9_\-=]{20,}\b"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"\bsk-proj-[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"\bsk-live-[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgho_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"https?://[^/\s:@]+:[^/\s:@]+@"),
)


def _is_secret_key(key: str) -> bool:
    return bool(_SECRET_KEY_RE.search(key))


def _scrub_string(value: str) -> str:
    scrubbed = value
    for pattern in _SECRET_VALUE_PATTERNS:
        scrubbed = pattern.sub("[REDACTED]", scrubbed)
    return scrubbed


def sanitize_value(value: Any) -> Any:
    """Return a deep copy with secret keys redacted and credential patterns scrubbed."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                continue
            if _is_secret_key(key):
                out[key] = "[REDACTED]"
            else:
                out[key] = sanitize_value(item)
        return out
    if isinstance(value, list):
        return [sanitize_value(item) for item in value]
    if isinstance(value, str):
        return _scrub_string(value)
    return value


def sanitize_tools_list(
    tools: list[dict[str, Any]] | tuple[dict[str, Any], ...],
) -> list[dict[str, Any]]:
    """Sanitize an MCP ``tools/list`` payload for storage in the catalog."""
    return [sanitize_value(tool) for tool in tools if isinstance(tool, dict)]


def find_unsanitized_secrets(value: Any, path: str = "$") -> list[str]:
    """Return paths that still look like credentials after sanitization."""
    leaks: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}"
            if isinstance(key, str) and _is_secret_key(key) and item != "[REDACTED]":
                leaks.append(child)
            leaks.extend(find_unsanitized_secrets(item, child))
        return leaks
    if isinstance(value, list):
        for index, item in enumerate(value):
            leaks.extend(find_unsanitized_secrets(item, f"{path}[{index}]"))
        return leaks
    if isinstance(value, str):
        for pattern in _SECRET_VALUE_PATTERNS:
            if pattern.search(value) and "[REDACTED]" not in value:
                leaks.append(path)
                break
    return leaks
