"""Re-export closed EvidenceLocation types from domain (ADR 0020 D3).

Canonical home: ``domain.citations.location``. This module keeps
``application.citations.location`` import paths stable for ``Citation`` /
contracts. ``require_evidence_location`` maps ``DomainValidationError`` to
``ApplicationValidationError`` for the application surface.
"""

from __future__ import annotations

from application.errors import ApplicationValidationError
from domain.citations.location import (
    AnchorLocation,
    CellRangeLocation,
    EvidenceLocation,
    LineRangeLocation,
    PageLocation,
    ParagraphLocation,
    SectionLocation,
    SlideLocation,
    is_evidence_location,
)
from domain.citations.location import (
    require_evidence_location as _require_evidence_location,
)
from domain.errors import DomainValidationError

__all__ = [
    "AnchorLocation",
    "CellRangeLocation",
    "EvidenceLocation",
    "LineRangeLocation",
    "PageLocation",
    "ParagraphLocation",
    "SectionLocation",
    "SlideLocation",
    "is_evidence_location",
    "require_evidence_location",
]


def require_evidence_location(
    value: object, field_name: str = "location"
) -> EvidenceLocation:
    """Validate *value* is a closed EvidenceLocation.

    Raises:
        ApplicationValidationError: Unknown or invalid location type.
    """
    try:
        return _require_evidence_location(value, field_name)
    except DomainValidationError as exc:
        raise ApplicationValidationError(str(exc)) from exc
