"""Strict client operation-id validation (ADR 0019 §5)."""

from __future__ import annotations

import re

_OPERATION_ID_LENGTH = 36
_UUID4_PATTERN = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
    re.ASCII | re.IGNORECASE,
)


def parse_operation_id(raw: str | None) -> str | None:
    """Return the lowercased UUIDv4 for *raw*, or ``None`` when it is not one.

    The length is checked before the pattern so oversized input is never
    scanned. Only ASCII hex digits are accepted, case-insensitively.

    Args:
        raw: Untrusted value from an entry point (for example an HTTP header).

    Returns:
        The canonical lowercase id, or ``None`` when missing or invalid.
    """
    if not isinstance(raw, str) or len(raw) != _OPERATION_ID_LENGTH:
        return None
    if not raw.isascii() or _UUID4_PATTERN.fullmatch(raw) is None:
        return None
    return raw.lower()
