"""Unit / boundary tests for accept_location_provenance (ADR 0020 D3 / #698)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from domain.citations.location import PageLocation, SectionLocation
from domain.citations.provenance import (
    AcceptedLocationProvenance,
    LocationProvenanceRejectionReason,
    RejectedLocationProvenance,
    accept_location_provenance,
    line_addressable_provenance,
    segments_provenance,
)


def test_absent_provenance_is_accepted_empty() -> None:
    result = accept_location_provenance("hello", None)
    assert isinstance(result, AcceptedLocationProvenance)
    assert result.is_empty
    assert result.segments == ()
    assert result.is_line_addressable is False


def test_empty_producer_is_accepted_empty() -> None:
    result = accept_location_provenance(
        "hello", segments_provenance(())
    )
    assert isinstance(result, AcceptedLocationProvenance)
    assert result.is_empty


def test_valid_segments_are_normalized() -> None:
    text = "abcdef"
    loc = PageLocation(page=1)
    raw = segments_provenance(((0, 3, loc), (3, 6, loc)))
    result = accept_location_provenance(text, raw)
    assert isinstance(result, AcceptedLocationProvenance)
    assert result.segments == ((0, 3, loc), (3, 6, loc))
    assert result.is_line_addressable is False
    assert result is not raw


def test_overlapping_and_same_start_segments_are_allowed() -> None:
    text = "abcdefghij"
    a = PageLocation(page=1)
    b = PageLocation(page=2)
    raw = segments_provenance(((0, 5, a), (0, 3, b), (2, 8, a)))
    result = accept_location_provenance(text, raw)
    assert isinstance(result, AcceptedLocationProvenance)
    assert len(result.segments) == 3


def test_line_addressable_is_accepted() -> None:
    result = accept_location_provenance(
        "line1\nline2\n", line_addressable_provenance()
    )
    assert isinstance(result, AcceptedLocationProvenance)
    assert result.is_line_addressable is True
    assert result.segments == ()
    assert not result.is_empty


def test_exclusive_mode_conflict_rejected() -> None:
    loc = PageLocation(page=1)

    @dataclass(frozen=True, slots=True)
    class Both:
        def segments(self):
            return ((0, 1, loc),)

        def is_line_addressable(self) -> bool:
            return True

    result = accept_location_provenance("ab", Both())
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.EXCLUSIVE_MODE_CONFLICT
    )


def test_out_of_bounds_rejected() -> None:
    loc = PageLocation(page=1)
    result = accept_location_provenance(
        "ab", segments_provenance(((0, 3, loc),))
    )
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.OUT_OF_BOUNDS
    )


def test_unordered_segments_rejected() -> None:
    loc = PageLocation(page=1)
    result = accept_location_provenance(
        "abcdef",
        segments_provenance(((2, 4, loc), (0, 2, loc))),
    )
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.UNORDERED_SEGMENTS
    )


def test_invalid_segment_shape_non_int_offsets() -> None:
    loc = PageLocation(page=1)
    result = accept_location_provenance(
        "ab", segments_provenance(((0.0, 1, loc),))  # type: ignore[arg-type]
    )
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.INVALID_SEGMENT_SHAPE
    )


def test_invalid_segment_shape_bool_offsets() -> None:
    loc = PageLocation(page=1)
    result = accept_location_provenance(
        "ab", segments_provenance(((False, True, loc),))  # type: ignore[arg-type]
    )
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.INVALID_SEGMENT_SHAPE
    )


def test_invalid_segment_shape_start_ge_end() -> None:
    loc = PageLocation(page=1)
    result = accept_location_provenance(
        "ab", segments_provenance(((1, 1, loc),))
    )
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.INVALID_SEGMENT_SHAPE
    )


def test_invalid_location_rejected() -> None:
    result = accept_location_provenance(
        "ab", segments_provenance(((0, 1, object()),))  # type: ignore[arg-type]
    )
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.INVALID_LOCATION
    )


def test_unreadable_missing_methods() -> None:
    result = accept_location_provenance("ab", object())
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
    )


def test_unreadable_producer_exception() -> None:
    class Boom:
        def segments(self):
            raise RuntimeError("producer failed")

        def is_line_addressable(self) -> bool:
            return False

    result = accept_location_provenance("ab", Boom())
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
    )


def test_unreadable_non_bool_line_addressable() -> None:
    class BadFlag:
        def segments(self):
            return None

        def is_line_addressable(self):
            return "yes"

    result = accept_location_provenance("ab", BadFlag())
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
    )


def test_precedence_unreadable_beats_exclusive() -> None:
    class BrokenBoth:
        def segments(self):
            raise RuntimeError("boom")

        def is_line_addressable(self) -> bool:
            return True

    result = accept_location_provenance("ab", BrokenBoth())
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
    )


def test_precedence_shape_before_bounds() -> None:
    """start >= end is shape; do not report out_of_bounds."""
    loc = PageLocation(page=1)
    result = accept_location_provenance(
        "ab", segments_provenance(((-1, -1, loc),))
    )
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.INVALID_SEGMENT_SHAPE
    )


def test_accept_never_raises_on_malformed_segments_container() -> None:
    class BadSegments:
        def segments(self):
            return "not-a-sequence-of-tuples"

        def is_line_addressable(self) -> bool:
            return False

    result = accept_location_provenance("ab", BadSegments())
    assert isinstance(result, RejectedLocationProvenance)
    assert result.reason in {
        LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE,
        LocationProvenanceRejectionReason.INVALID_SEGMENT_SHAPE,
    }


def test_section_location_segments_accepted() -> None:
    text = "# Title\nbody"
    loc = SectionLocation(heading="Title")
    result = accept_location_provenance(
        text, segments_provenance(((0, 7, loc),))
    )
    assert isinstance(result, AcceptedLocationProvenance)
    assert result.segments[0][2] == loc


def test_accepted_instance_is_revalidated_against_text() -> None:
    """Forged AcceptedLocationProvenance must not bypass soft-reject."""
    forged = AcceptedLocationProvenance(
        segments=((5, 999, object()), (0, 1, "x"))  # type: ignore[arg-type]
    )
    result = accept_location_provenance("short", forged)
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.OUT_OF_BOUNDS
    )


def test_valid_accepted_instance_is_reaccepted() -> None:
    loc = PageLocation(page=1)
    accepted = AcceptedLocationProvenance(segments=((0, 2, loc),))
    result = accept_location_provenance("ab", accepted)
    assert isinstance(result, AcceptedLocationProvenance)
    assert result.segments == ((0, 2, loc),)


def test_accepted_non_iterable_segments_is_unreadable() -> None:
    forged = AcceptedLocationProvenance(segments=5)  # type: ignore[arg-type]
    result = accept_location_provenance("ab", forged)
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
    )


def test_accepted_non_bool_line_flag_is_unreadable() -> None:
    forged = AcceptedLocationProvenance(
        is_line_addressable="yes"  # type: ignore[arg-type]
    )
    result = accept_location_provenance("ab", forged)
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
    )


def test_accepted_raising_segments_iter_is_unreadable() -> None:
    class BoomSeq:
        def __iter__(self):
            raise ValueError("iter boom")

        def __bool__(self) -> bool:
            return True

    forged = AcceptedLocationProvenance(segments=BoomSeq())  # type: ignore[arg-type]
    result = accept_location_provenance("ab", forged)
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
    )


def test_unreadable_when_getattr_raises() -> None:
    class ExplodingAttr:
        @property
        def segments(self):
            raise RuntimeError("descriptor boom")

        def is_line_addressable(self) -> bool:
            return False

    result = accept_location_provenance("ab", ExplodingAttr())
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
    )


def test_unreadable_when_iteration_raises() -> None:
    class BoomIter:
        def __iter__(self):
            raise RuntimeError("iter boom")

    class BadIterable:
        def segments(self):
            return BoomIter()

        def is_line_addressable(self) -> bool:
            return False

    result = accept_location_provenance("ab", BadIterable())
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.UNREADABLE_PROVENANCE
    )


def test_global_precedence_shape_beats_later_bounds_and_order() -> None:
    """Shape on any segment wins over bounds/order on earlier segments."""
    loc = PageLocation(page=1)
    # Segment 0: valid shape but out of bounds; segment 1: shape fail.
    result = accept_location_provenance(
        "ab",
        segments_provenance(
            ((0, 99, loc), (1, 1, loc))  # type: ignore[list-item]
        ),
    )
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.INVALID_SEGMENT_SHAPE
    )


def test_global_precedence_bounds_beats_later_unordered() -> None:
    loc = PageLocation(page=1)
    result = accept_location_provenance(
        "abcdef",
        segments_provenance(((0, 99, loc), (5, 6, loc), (1, 2, loc))),
    )
    assert result == RejectedLocationProvenance(
        LocationProvenanceRejectionReason.OUT_OF_BOUNDS
    )
