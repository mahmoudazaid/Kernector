"""ParentSourceReference for citation fallback (ADR 0020 D10).

Mirrored ``source_id`` / ``source_type`` fields — does **not** import
``application.contracts`` (cycle prevention).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from application.errors import ApplicationValidationError

AuthorizationResult = Literal["allowed", "denied", "not_checked"]

_AUTH_RESULTS: frozenset[str] = frozenset(
    {"allowed", "denied", "not_checked"}
)
_AUTH_RESULTS_DISPLAY = str(sorted(_AUTH_RESULTS))
_MAX_TITLE = 512
_MAX_URI = 2048


def _require_text(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise ApplicationValidationError(
            f"{field_name} must be a non-empty string, "
            f"got {type(value).__name__}"
        )
    if not value.strip():
        raise ApplicationValidationError(f"{field_name} must be non-empty")
    return value


def _require_optional_bounded(
    value: object, field_name: str, *, max_length: int
) -> str | None:
    if value is None:
        return None
    text = _require_text(value, field_name)
    if len(text) > max_length:
        raise ApplicationValidationError(
            f"{field_name} must be at most {max_length} characters, "
            f"got {len(text)}"
        )
    return text


@dataclass(frozen=True, slots=True)
class ParentSourceReference:
    """Provider-agnostic parent resource pointer for navigation fallback."""

    source_id: str
    source_type: str
    title: str | None = None
    canonical_uri: str | None = None
    workspace_id: str | None = None
    authorization_result: str = "not_checked"
    fallback_allowed: bool = False
    fallback_used: bool = False

    def __post_init__(self) -> None:
        _require_text(self.source_id, "source_id")
        _require_text(self.source_type, "source_type")
        _require_optional_bounded(self.title, "title", max_length=_MAX_TITLE)
        _require_optional_bounded(
            self.canonical_uri, "canonical_uri", max_length=_MAX_URI
        )
        if self.workspace_id is not None:
            _require_text(self.workspace_id, "workspace_id")
        if (
            not isinstance(self.authorization_result, str)
            or self.authorization_result not in _AUTH_RESULTS
        ):
            raise ApplicationValidationError(
                "authorization_result must be one of "
                f"{_AUTH_RESULTS_DISPLAY}"
            )
        if not isinstance(self.fallback_allowed, bool):
            raise ApplicationValidationError(
                "fallback_allowed must be a bool, "
                f"got {type(self.fallback_allowed).__name__}"
            )
        if not isinstance(self.fallback_used, bool):
            raise ApplicationValidationError(
                "fallback_used must be a bool, "
                f"got {type(self.fallback_used).__name__}"
            )
        if self.fallback_used and not self.fallback_allowed:
            raise ApplicationValidationError(
                "fallback_used=True requires fallback_allowed=True"
            )


def require_parent_source_reference(
    value: object, field_name: str = "parent_source"
) -> ParentSourceReference:
    """Validate *value* is a ParentSourceReference instance."""
    if not isinstance(value, ParentSourceReference):
        raise ApplicationValidationError(
            f"{field_name} must be a ParentSourceReference, "
            f"got {type(value).__name__}"
        )
    return value
