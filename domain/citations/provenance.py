"""Location provenance acceptance (ADR 0020 D3 / #698).

Soft-validates raw producer provenance into an immutable accepted form or a
closed rejection reason. Never raises on producer defects.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from domain.citations.location import EvidenceLocation, require_evidence_location
from domain.errors import DomainValidationError


class LocationProvenanceRejectionReason(StrEnum):
    """Closed rejection codes for location provenance soft-reject."""

    UNREADABLE_PROVENANCE = "unreadable_provenance"
    EXCLUSIVE_MODE_CONFLICT = "exclusive_mode_conflict"
    INVALID_SEGMENT_SHAPE = "invalid_segment_shape"
    OUT_OF_BOUNDS = "out_of_bounds"
    UNORDERED_SEGMENTS = "unordered_segments"
    INVALID_LOCATION = "invalid_location"


@dataclass(frozen=True, slots=True)
class AcceptedLocationProvenance:
    """Normalized trusted provenance; never holds a live producer.

    Exactly one of non-empty ``segments`` xor ``is_line_addressable``; empty
    accepted form (no segments, not line-addressable) means absent.

    Instances attached at create time are still re-validated against the
    document text at the ingest accept boundary.
    """

    segments: tuple[tuple[int, int, EvidenceLocation], ...] = ()
    is_line_addressable: bool = False

    def __post_init__(self) -> None:
        if self.segments and self.is_line_addressable:
            raise ValueError(
                "AcceptedLocationProvenance cannot be both segments "
                "and line-addressable"
            )

    @property
    def is_empty(self) -> bool:
        """True when provenance is absent (empty modes)."""
        return not self.segments and not self.is_line_addressable


@dataclass(frozen=True, slots=True)
class RejectedLocationProvenance:
    """Soft-reject outcome with a closed reason code."""

    reason: LocationProvenanceRejectionReason


_EMPTY_ACCEPTED: Final = AcceptedLocationProvenance()


@dataclass(frozen=True, slots=True)
class _SegmentsProvenance:
    """Format-agnostic segments helper for tests and future producers."""

    _segments: tuple[tuple[int, int, EvidenceLocation], ...]

    def segments(self) -> Sequence[tuple[int, int, EvidenceLocation]]:
        return self._segments

    def is_line_addressable(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class _LineAddressableProvenance:
    """Format-agnostic line-addressable helper."""

    def segments(self) -> None:
        return None

    def is_line_addressable(self) -> bool:
        return True


def segments_provenance(
    segments: Sequence[tuple[int, int, EvidenceLocation]],
) -> _SegmentsProvenance:
    """Build a Protocol-satisfying segments producer (tests / helpers)."""
    return _SegmentsProvenance(tuple(segments))


def line_addressable_provenance() -> _LineAddressableProvenance:
    """Build a Protocol-satisfying line-addressable producer."""
    return _LineAddressableProvenance()


def accept_location_provenance(
    text: str,
    provenance: object | None,
) -> AcceptedLocationProvenance | RejectedLocationProvenance:
    """Validate and normalize raw producer provenance.

    Never raises on producer defects. Returns Accepted (possibly empty) or
    Rejected with a closed reason. Deterministic precedence is **global**
    across all segments (first match wins):

    1. unreadable_provenance
    2. exclusive_mode_conflict
    3. invalid_segment_shape (any segment)
    4. out_of_bounds (any segment)
    5. unordered_segments (first decrease)
    6. invalid_location (any segment)
    """
    if provenance is None:
        return _EMPTY_ACCEPTED

    if isinstance(provenance, AcceptedLocationProvenance):
        if not isinstance(provenance.is_line_addressable, bool):
            return RejectedLocationProvenance(
                LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
            )
        if provenance.is_line_addressable or not provenance.segments:
            return provenance
        try:
            items = list(provenance.segments)
        except Exception:
            return RejectedLocationProvenance(
                LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
            )
        return _validate_segments(text, items)

    segments_fn = _safe_getattr(provenance, "segments")
    line_fn = _safe_getattr(provenance, "is_line_addressable")
    if segments_fn is _UNREADABLE or line_fn is _UNREADABLE:
        return RejectedLocationProvenance(
            LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
        )
    if not callable(segments_fn) or not callable(line_fn):
        return RejectedLocationProvenance(
            LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
        )

    try:
        raw_segments = segments_fn()
    except Exception:
        return RejectedLocationProvenance(
            LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
        )

    try:
        line_flag = line_fn()
    except Exception:
        return RejectedLocationProvenance(
            LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
        )

    if not isinstance(line_flag, bool):
        return RejectedLocationProvenance(
            LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
        )

    if raw_segments is None:
        if line_flag:
            return AcceptedLocationProvenance(is_line_addressable=True)
        return _EMPTY_ACCEPTED

    if isinstance(raw_segments, (str, bytes)):
        return RejectedLocationProvenance(
            LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
        )

    try:
        items = list(iter(raw_segments))
    except Exception:
        return RejectedLocationProvenance(
            LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
        )

    if not items:
        if line_flag:
            return AcceptedLocationProvenance(is_line_addressable=True)
        return _EMPTY_ACCEPTED

    if line_flag:
        return RejectedLocationProvenance(
            LocationProvenanceRejectionReason.EXCLUSIVE_MODE_CONFLICT
        )

    return _validate_segments(text, items)


class _Unreadable:
    """Sentinel for getattr that raised."""


_UNREADABLE: Final = _Unreadable()


def _safe_getattr(obj: object, name: str) -> object:
    """getattr that treats any raised error as unreadable provenance."""
    try:
        return getattr(obj, name, None)
    except Exception:
        return _UNREADABLE


def _validate_segments(
    text: str,
    items: list[object],
) -> AcceptedLocationProvenance | RejectedLocationProvenance:
    """Validate segment list with global reason precedence across all items."""
    text_len = len(text)

    # Pass 3: shape (first bad wins).
    for item in items:
        shape = _segment_shape(item)
        if shape is not None:
            return RejectedLocationProvenance(shape)

    # Pass 4: bounds.
    for item in items:
        start, end, _location = item  # type: ignore[misc]
        assert isinstance(start, int) and not isinstance(start, bool)
        assert isinstance(end, int) and not isinstance(end, bool)
        if not (0 <= start < end <= text_len):
            return RejectedLocationProvenance(
                LocationProvenanceRejectionReason.OUT_OF_BOUNDS
            )

    # Pass 5: ordering (non-decreasing start).
    prev_start: int | None = None
    for item in items:
        start, _end, _location = item  # type: ignore[misc]
        assert isinstance(start, int) and not isinstance(start, bool)
        if prev_start is not None and start < prev_start:
            return RejectedLocationProvenance(
                LocationProvenanceRejectionReason.UNORDERED_SEGMENTS
            )
        prev_start = start

    # Pass 6: location types + normalize.
    normalized: list[tuple[int, int, EvidenceLocation]] = []
    for item in items:
        start, end, location = item  # type: ignore[misc]
        assert isinstance(start, int) and not isinstance(start, bool)
        assert isinstance(end, int) and not isinstance(end, bool)
        try:
            loc = require_evidence_location(location)
        except DomainValidationError:
            return RejectedLocationProvenance(
                LocationProvenanceRejectionReason.INVALID_LOCATION
            )
        normalized.append((start, end, loc))

    return AcceptedLocationProvenance(segments=tuple(normalized))


def _segment_shape(
    item: object,
) -> LocationProvenanceRejectionReason | None:
    """Return INVALID_SEGMENT_SHAPE when arity/types/start>=end fail."""
    if not isinstance(item, tuple) or len(item) != 3:
        return LocationProvenanceRejectionReason.INVALID_SEGMENT_SHAPE

    start, end, _location = item
    if not isinstance(start, int) or isinstance(start, bool):
        return LocationProvenanceRejectionReason.INVALID_SEGMENT_SHAPE
    if not isinstance(end, int) or isinstance(end, bool):
        return LocationProvenanceRejectionReason.INVALID_SEGMENT_SHAPE
    if start >= end:
        return LocationProvenanceRejectionReason.INVALID_SEGMENT_SHAPE
    return None
