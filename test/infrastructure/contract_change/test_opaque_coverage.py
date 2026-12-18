"""Representative opaque misses from the pinned unreported sample."""

from __future__ import annotations

import json
from pathlib import Path

from infrastructure.contract_change.opaque import opaque_surfaces_differ

_CASES = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "spikes"
        / "735_api_contract_change"
        / "opaque_unreported_cases.json"
    ).read_text(encoding="utf-8")
)


def _spec(header: dict) -> bytes:
    document = {
        "openapi": "3.0.3",
        "info": {"title": "t", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "headers": {"X-Test": header},
                        }
                    }
                }
            }
        },
    }
    return json.dumps(document).encode("utf-8")


def test_representative_header_pattern_is_an_opaque_mismatch() -> None:
    case = next(item for item in _CASES if item["id"] == "header_pattern")
    assert (
        opaque_surfaces_differ(_spec(case["base_header"]), _spec(case["cand_header"]))
        is True
    )


def test_identical_documents_are_not_an_opaque_mismatch() -> None:
    raw = _spec({"schema": {"type": "string"}})
    assert opaque_surfaces_differ(raw, raw) is False
