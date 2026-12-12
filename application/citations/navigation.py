"""CitationNavigation status / reason contract (ADR 0020 D6).

No imports from ``application.contracts`` — URI cross-checks run on Citation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from application.errors import ApplicationValidationError

NavigationStatus = Literal[
    "available", "source_only", "unavailable", "unsupported"
]
NavigationReason = Literal[
    "missing_uri",
    "unauthorized",
    "deleted",
    "unsupported_format",
    "legacy_ingest",
    "not_resolvable",
]

_STATUSES: frozenset[str] = frozenset(
    {"available", "source_only", "unavailable", "unsupported"}
)
_STATUSES_DISPLAY = str(sorted(_STATUSES))
_REASONS: frozenset[str] = frozenset(
    {
        "missing_uri",
        "unauthorized",
        "deleted",
        "unsupported_format",
        "legacy_ingest",
        "not_resolvable",
    }
)
_REASONS_DISPLAY = str(sorted(_REASONS))


@dataclass(frozen=True, slots=True)
class CitationNavigation:
    """Structural navigation status for a citation (authorization is separate)."""

    status: str
    reason: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.status, str) or self.status not in _STATUSES:
            raise ApplicationValidationError(
                f"navigation status must be one of {_STATUSES_DISPLAY}"
            )
        if self.status == "available":
            if self.reason is not None:
                raise ApplicationValidationError(
                    "navigation reason must be None when status is available"
                )
            return
        if self.reason is None:
            raise ApplicationValidationError(
                "navigation reason is required when status is not available"
            )
        if not isinstance(self.reason, str) or self.reason not in _REASONS:
            raise ApplicationValidationError(
                f"navigation reason must be one of {_REASONS_DISPLAY}"
            )
        if (
            self.status == "unsupported"
            and self.reason != "unsupported_format"
        ):
            raise ApplicationValidationError(
                "unsupported status requires reason unsupported_format"
            )


def require_citation_navigation(
    value: object, field_name: str = "navigation"
) -> CitationNavigation:
    """Validate *value* is a CitationNavigation instance."""
    if not isinstance(value, CitationNavigation):
        raise ApplicationValidationError(
            f"{field_name} must be a CitationNavigation, "
            f"got {type(value).__name__}"
        )
    return value
