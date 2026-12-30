"""Supported relationship filter keys (must match sql_store)."""

from __future__ import annotations

SUPPORTED_FILTER_KEYS = frozenset(
    {
        "origin",
        "verification",
        "freshness",
        "needs_reconfirmation",
        "verified_current",
    }
)

DEFAULT_FILTERS = {"verified_current": "true"}


class UnsupportedRelationshipFilterError(ValueError):
    """Raised when a filter key is not supported by the product store."""


def validate_relationship_filters(filters: dict[str, str] | None) -> dict[str, str]:
    """Fail closed on unsupported filter keys."""
    if filters is None:
        return dict(DEFAULT_FILTERS)
    unknown = sorted(set(filters) - SUPPORTED_FILTER_KEYS)
    if unknown:
        raise UnsupportedRelationshipFilterError(
            f"unsupported relationship filter keys: {unknown}"
        )
    return dict(filters)
