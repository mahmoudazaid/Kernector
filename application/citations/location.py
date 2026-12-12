"""Closed EvidenceLocation types for citation provenance (ADR 0020).

No imports from ``application.contracts`` — keeps the citations package
acyclic when contracts imports these types.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from application.errors import ApplicationValidationError

_A1_PATTERN = re.compile(r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")
_A1_PARTS = re.compile(r"^([A-Za-z]{1,3})([1-9][0-9]{0,6})$")
_ANCHOR_PATTERN = re.compile(r"^[A-Za-z0-9._~-]+$")

_MAX_SECTION = 256
_MAX_SHEET = 64
_MAX_HEADING = 256
_MAX_ANCHOR = 128
_MAX_LINE_SPAN = 500


def _require_positive_int(value: object, field_name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ApplicationValidationError(
            f"{field_name} must be a positive integer, "
            f"got {type(value).__name__}"
        )
    if value < 1:
        raise ApplicationValidationError(
            f"{field_name} must be a positive integer, got {value}"
        )
    return value


def _require_optional_positive_int(
    value: object, field_name: str
) -> int | None:
    if value is None:
        return None
    return _require_positive_int(value, field_name)


def _require_bounded_text(
    value: object, field_name: str, *, max_length: int
) -> str:
    if not isinstance(value, str):
        raise ApplicationValidationError(
            f"{field_name} must be a non-empty string, "
            f"got {type(value).__name__}"
        )
    if not value.strip():
        raise ApplicationValidationError(f"{field_name} must be non-empty")
    if len(value) > max_length:
        raise ApplicationValidationError(
            f"{field_name} must be at most {max_length} characters, "
            f"got {len(value)}"
        )
    return value


def _require_optional_bounded_text(
    value: object, field_name: str, *, max_length: int
) -> str | None:
    if value is None:
        return None
    return _require_bounded_text(value, field_name, max_length=max_length)


def _column_index(letters: str) -> int:
    total = 0
    for char in letters.upper():
        total = total * 26 + (ord(char) - ord("A") + 1)
    return total


def _parse_a1(value: object, field_name: str) -> tuple[str, int, int]:
    if not isinstance(value, str):
        raise ApplicationValidationError(
            f"{field_name} must be an A1 cell reference string, "
            f"got {type(value).__name__}"
        )
    if not _A1_PATTERN.fullmatch(value):
        raise ApplicationValidationError(
            f"{field_name} must be a valid A1 reference, got {value!r}"
        )
    match = _A1_PARTS.fullmatch(value)
    assert match is not None
    letters, row_text = match.groups()
    return value, _column_index(letters), int(row_text)


def _require_anchor_token(value: object, field_name: str) -> str:
    text = _require_bounded_text(value, field_name, max_length=_MAX_ANCHOR)
    if not _ANCHOR_PATTERN.fullmatch(text):
        raise ApplicationValidationError(
            f"{field_name} must match [A-Za-z0-9._~-], got {text!r}"
        )
    return text


@dataclass(frozen=True, slots=True)
class PageLocation:
    """1-based page index inside a paginated document."""

    page: int
    location_type: Literal["page"] = field(default="page", init=False)

    def __post_init__(self) -> None:
        _require_positive_int(self.page, "page")


@dataclass(frozen=True, slots=True)
class ParagraphLocation:
    """1-based paragraph with optional page and section context."""

    paragraph: int
    page: int | None = None
    section: str | None = None
    location_type: Literal["paragraph"] = field(
        default="paragraph", init=False
    )

    def __post_init__(self) -> None:
        _require_positive_int(self.paragraph, "paragraph")
        _require_optional_positive_int(self.page, "page")
        _require_optional_bounded_text(
            self.section, "section", max_length=_MAX_SECTION
        )


@dataclass(frozen=True, slots=True)
class CellRangeLocation:
    """Inclusive A1 cell range; axes validated independently."""

    start: str
    end: str
    sheet: str | None = None
    location_type: Literal["cell_range"] = field(
        default="cell_range", init=False
    )

    def __post_init__(self) -> None:
        start_raw, start_col, start_row = _parse_a1(self.start, "start")
        end_raw, end_col, end_row = _parse_a1(self.end, "end")
        if end_col < start_col or end_row < start_row:
            raise ApplicationValidationError(
                "cell_range end must not invert either A1 axis "
                f"(start={start_raw!r}, end={end_raw!r})"
            )
        _require_optional_bounded_text(
            self.sheet, "sheet", max_length=_MAX_SHEET
        )


@dataclass(frozen=True, slots=True)
class SlideLocation:
    """1-based slide index."""

    slide: int
    location_type: Literal["slide"] = field(default="slide", init=False)

    def __post_init__(self) -> None:
        _require_positive_int(self.slide, "slide")


@dataclass(frozen=True, slots=True)
class LineRangeLocation:
    """Inclusive 1-based line range with max span 500."""

    start: int
    end: int
    location_type: Literal["line_range"] = field(
        default="line_range", init=False
    )

    def __post_init__(self) -> None:
        _require_positive_int(self.start, "start")
        if not isinstance(self.end, int) or isinstance(self.end, bool):
            raise ApplicationValidationError(
                f"end must be a positive integer, got {type(self.end).__name__}"
            )
        if self.end < self.start:
            raise ApplicationValidationError(
                f"end must be >= start, got start={self.start}, end={self.end}"
            )
        span = self.end - self.start + 1
        if span > _MAX_LINE_SPAN:
            raise ApplicationValidationError(
                f"line_range inclusive span must be <= {_MAX_LINE_SPAN}, "
                f"got {span}"
            )


@dataclass(frozen=True, slots=True)
class SectionLocation:
    """Heading-based section with optional fragment anchor."""

    heading: str
    anchor: str | None = None
    location_type: Literal["section"] = field(default="section", init=False)

    def __post_init__(self) -> None:
        _require_bounded_text(self.heading, "heading", max_length=_MAX_HEADING)
        if self.anchor is not None:
            _require_anchor_token(self.anchor, "anchor")


@dataclass(frozen=True, slots=True)
class AnchorLocation:
    """Fragment-style anchor token."""

    anchor: str
    location_type: Literal["anchor"] = field(default="anchor", init=False)

    def __post_init__(self) -> None:
        _require_anchor_token(self.anchor, "anchor")


EvidenceLocation = (
    PageLocation
    | ParagraphLocation
    | CellRangeLocation
    | SlideLocation
    | LineRangeLocation
    | SectionLocation
    | AnchorLocation
)

_EVIDENCE_LOCATION_TYPES: tuple[type, ...] = (
    PageLocation,
    ParagraphLocation,
    CellRangeLocation,
    SlideLocation,
    LineRangeLocation,
    SectionLocation,
    AnchorLocation,
)


def is_evidence_location(value: object) -> bool:
    """Return True when *value* is one of the seven closed location types."""
    return isinstance(value, _EVIDENCE_LOCATION_TYPES)


def require_evidence_location(
    value: object, field_name: str = "location"
) -> EvidenceLocation:
    """Validate *value* is a closed EvidenceLocation.

    Raises:
        ApplicationValidationError: Unknown or invalid location type.
    """
    if not is_evidence_location(value):
        raise ApplicationValidationError(
            f"{field_name} must be an EvidenceLocation, "
            f"got {type(value).__name__}"
        )
    return value  # type: ignore[return-value]
