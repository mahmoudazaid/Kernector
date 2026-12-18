"""Coverage matrix for keyword×location pairs the pinned engine reports.

Pairs listed in the #735 unreported fixture are known misses (opaque). Any
keyword×location absent from both the covered set and that fixture is an
unknown path and must not be treated as ``non_breaking``.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

CoverageStatus = Literal["covered", "unreported", "unknown"]

# Representative pairs oasdiff v1.44.0 reported on the #735 fixture set.
_COVERED: frozenset[tuple[str, str]] = frozenset(
    {
        ("path", "removed"),
        ("path", "added"),
        ("request_body", "required"),
        ("response_body", "type"),
        ("response_body", "required"),
        ("response_status", "removed"),
        ("security", "removed"),
        ("parameter", "removed"),
    }
)

_UNREPORTED_PATH = (
    Path(__file__).resolve().parents[2]
    / "test"
    / "spikes"
    / "735_api_contract_change"
    / "opaque_unreported_cases.json"
)


@lru_cache(maxsize=1)
def unreported_pairs() -> frozenset[tuple[str, str]]:
    """Load representative unreported keyword×location pairs from the spike fixture."""
    payload = json.loads(_UNREPORTED_PATH.read_text(encoding="utf-8"))
    return frozenset((str(item["location"]), str(item["change"])) for item in payload)


def coverage_status(keyword: str, location: str) -> CoverageStatus:
    """Classify one keyword×location pair.

    Absent pairs return ``unknown`` (fail closed). They are not covered and
    they are not in the pinned unreported sample.
    """
    pair = (location, keyword)
    if pair in _COVERED:
        return "covered"
    if pair in unreported_pairs():
        return "unreported"
    return "unknown"
