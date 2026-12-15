"""Load spike fixtures from docs/spikes/649-external-mcp-execution/fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FIXTURE_DIR = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "spikes"
    / "649-external-mcp-execution"
    / "fixtures"
)


def load_fixture(name: str) -> dict[str, Any]:
    path = FIXTURE_DIR / name
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise TypeError(f"fixture {name} must be an object")
    return data
