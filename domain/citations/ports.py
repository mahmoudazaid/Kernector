"""Location provenance port (ADR 0020 D3).

Shape locked here so infrastructure parsers/adapters and knowledge carriers
can implement or carry provenance without importing ``application``.
Acceptance / soft-reject: ``domain.citations.provenance`` (#698). Real format
producers → #699; chunk location derivation → #700.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from domain.citations.location import EvidenceLocation


@runtime_checkable
class LocationProvenance(Protocol):
    """Trusted closed-location spans or line-addressable text.

    A producer supplies **exactly one** of:

    1. **Segments** via ``segments()``: ordered
       ``(start_offset, end_offset, location)`` over extracted text, where
       offsets are character indexes (Python ``str`` code points),
       ``0 <= start < end <= len(text)``, segments are non-decreasing by
       ``start``, and each ``location`` is a closed ``EvidenceLocation``; or
    2. **Line-addressable** via ``is_line_addressable()`` True: the whole text
       maps 1:1 to source lines so chunkers may derive ``line_range``.

    Empty / absent provenance (no segments and not line-addressable) is valid.
    Invalid / out-of-bounds / unknown-type provenance is rejected at the
    producer boundary.
    """

    def segments(self) -> Sequence[tuple[int, int, EvidenceLocation]] | None:
        """Character-offset spans, or ``None`` when absent / line-only."""
        ...

    def is_line_addressable(self) -> bool:
        """True when the whole text maps 1:1 to source lines."""
        ...
