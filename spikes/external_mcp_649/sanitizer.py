"""Sanitize external MCP evidence; strip secrets and credential-like keys."""

from __future__ import annotations

import re
from typing import Any

_SECRET_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|auth|credential|"
    r"bearer|cookie|private[_-]?key|access[_-]?key|refresh)",
    re.IGNORECASE,
)
_SECRET_VALUE_RE = re.compile(
    r"(?i)(bearer\s+[a-z0-9._\-]+|sk-[a-z0-9]{10,}|ghp_[a-z0-9]{20,}|"
    r"xox[baprs]-[a-z0-9\-]{10,})"
)


def _is_secret_key(key: str) -> bool:
    return bool(_SECRET_KEY_RE.search(key))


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
        return _SECRET_VALUE_RE.sub("[REDACTED]", value)
    return value


def sanitize_tools_list(tools: list[dict[str, Any]] | tuple[dict[str, Any], ...]) -> list[dict[str, Any]]:
    """Sanitize an MCP ``tools/list`` payload for storage in the catalog."""
    return [sanitize_value(tool) for tool in tools if isinstance(tool, dict)]
