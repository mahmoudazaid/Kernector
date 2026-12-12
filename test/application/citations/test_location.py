"""Unit tests for closed EvidenceLocation types (ADR 0020)."""

from __future__ import annotations

import pytest

from application.citations.location import (
    AnchorLocation,
    CellRangeLocation,
    LineRangeLocation,
    PageLocation,
    ParagraphLocation,
    SectionLocation,
    SlideLocation,
    is_evidence_location,
)
from application.errors import ApplicationValidationError


def test_page_location_accepts_positive_page() -> None:
    loc = PageLocation(page=1)
    assert loc.page == 1
    assert loc.location_type == "page"
    assert is_evidence_location(loc)


@pytest.mark.parametrize("bad", [0, -1, True, False, 1.5, "1", None])
def test_page_location_rejects_invalid_page(bad: object) -> None:
    with pytest.raises(ApplicationValidationError, match="page"):
        PageLocation(page=bad)  # type: ignore[arg-type]


def test_paragraph_location_accepts_optional_page_and_section() -> None:
    loc = ParagraphLocation(paragraph=2, page=3, section="Intro")
    assert loc.paragraph == 2
    assert loc.page == 3
    assert loc.section == "Intro"
    assert loc.location_type == "paragraph"


def test_paragraph_location_accepts_paragraph_only() -> None:
    loc = ParagraphLocation(paragraph=1)
    assert loc.page is None
    assert loc.section is None


@pytest.mark.parametrize("bad", [0, -1, True, "2"])
def test_paragraph_location_rejects_invalid_paragraph(bad: object) -> None:
    with pytest.raises(ApplicationValidationError, match="paragraph"):
        ParagraphLocation(paragraph=bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [0, -1, True, "1"])
def test_paragraph_location_rejects_invalid_optional_page(bad: object) -> None:
    with pytest.raises(ApplicationValidationError, match="page"):
        ParagraphLocation(paragraph=1, page=bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_paragraph_location_rejects_blank_section(blank: str) -> None:
    with pytest.raises(ApplicationValidationError, match="section"):
        ParagraphLocation(paragraph=1, section=blank)


def test_paragraph_location_rejects_oversized_section() -> None:
    with pytest.raises(ApplicationValidationError, match="section"):
        ParagraphLocation(paragraph=1, section="x" * 257)


def test_cell_range_accepts_valid_a1_same_cell() -> None:
    loc = CellRangeLocation(start="A1", end="A1", sheet="Sheet1")
    assert loc.start == "A1"
    assert loc.end == "A1"
    assert loc.sheet == "Sheet1"
    assert loc.location_type == "cell_range"


def test_cell_range_accepts_expanded_range() -> None:
    loc = CellRangeLocation(start="B2", end="D10")
    assert loc.sheet is None


def test_cell_range_accepts_case_insensitive_letters() -> None:
    loc = CellRangeLocation(start="aa1", end="AB2")
    assert loc.start == "aa1"


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("B1", "A1"),  # inverted columns
        ("A2", "A1"),  # inverted rows
        ("C5", "B4"),  # both inverted
    ],
)
def test_cell_range_rejects_inverted_axes(start: str, end: str) -> None:
    with pytest.raises(ApplicationValidationError, match="cell_range|A1|axis"):
        CellRangeLocation(start=start, end=end)


@pytest.mark.parametrize("bad", ["", "1A", "AAAA1", "A0", "A01", "A-1", "A1.0"])
def test_cell_range_rejects_invalid_a1(bad: str) -> None:
    with pytest.raises(ApplicationValidationError, match="A1|start|end"):
        CellRangeLocation(start=bad, end="B2")


def test_cell_range_rejects_oversized_sheet() -> None:
    with pytest.raises(ApplicationValidationError, match="sheet"):
        CellRangeLocation(start="A1", end="B2", sheet="s" * 65)


@pytest.mark.parametrize("blank", ["", "  "])
def test_cell_range_rejects_blank_sheet(blank: str) -> None:
    with pytest.raises(ApplicationValidationError, match="sheet"):
        CellRangeLocation(start="A1", end="B2", sheet=blank)


def test_slide_location_accepts_positive_slide() -> None:
    loc = SlideLocation(slide=4)
    assert loc.slide == 4
    assert loc.location_type == "slide"


@pytest.mark.parametrize("bad", [0, -1, True, "1"])
def test_slide_location_rejects_invalid_slide(bad: object) -> None:
    with pytest.raises(ApplicationValidationError, match="slide"):
        SlideLocation(slide=bad)  # type: ignore[arg-type]


def test_line_range_accepts_inclusive_span() -> None:
    loc = LineRangeLocation(start=1, end=500)
    assert loc.start == 1
    assert loc.end == 500
    assert loc.location_type == "line_range"


def test_line_range_rejects_span_over_500() -> None:
    with pytest.raises(ApplicationValidationError, match="line_range|span|500"):
        LineRangeLocation(start=1, end=501)


def test_line_range_rejects_end_before_start() -> None:
    with pytest.raises(ApplicationValidationError, match="end|start"):
        LineRangeLocation(start=5, end=4)


@pytest.mark.parametrize("bad", [0, -1, True, "1"])
def test_line_range_rejects_invalid_start(bad: object) -> None:
    with pytest.raises(ApplicationValidationError, match="start"):
        LineRangeLocation(start=bad, end=2)  # type: ignore[arg-type]


def test_section_location_accepts_heading_and_optional_anchor() -> None:
    loc = SectionLocation(heading="Overview", anchor="overview")
    assert loc.heading == "Overview"
    assert loc.anchor == "overview"
    assert loc.location_type == "section"


def test_section_location_accepts_heading_only() -> None:
    assert SectionLocation(heading="Overview").anchor is None


@pytest.mark.parametrize("blank", ["", "  "])
def test_section_location_rejects_blank_heading(blank: str) -> None:
    with pytest.raises(ApplicationValidationError, match="heading"):
        SectionLocation(heading=blank)


def test_section_location_rejects_oversized_heading() -> None:
    with pytest.raises(ApplicationValidationError, match="heading"):
        SectionLocation(heading="h" * 257)


def test_section_location_rejects_invalid_anchor_charset() -> None:
    with pytest.raises(ApplicationValidationError, match="anchor"):
        SectionLocation(heading="Overview", anchor="bad anchor!")


def test_anchor_location_accepts_valid_anchor() -> None:
    loc = AnchorLocation(anchor="sec.1_intro~2-a")
    assert loc.anchor == "sec.1_intro~2-a"
    assert loc.location_type == "anchor"


@pytest.mark.parametrize("blank", ["", "  "])
def test_anchor_location_rejects_blank(blank: str) -> None:
    with pytest.raises(ApplicationValidationError, match="anchor"):
        AnchorLocation(anchor=blank)


def test_anchor_location_rejects_oversized() -> None:
    with pytest.raises(ApplicationValidationError, match="anchor"):
        AnchorLocation(anchor="a" * 129)


def test_anchor_location_rejects_invalid_charset() -> None:
    with pytest.raises(ApplicationValidationError, match="anchor"):
        AnchorLocation(anchor="has/slash")


def test_is_evidence_location_rejects_unknown_objects() -> None:
    assert not is_evidence_location(object())
    assert not is_evidence_location({"location_type": "page", "page": 1})
