"""Isolate #608 harness imports without a top-level spikes package."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_HARNESS_ROOT = _REPO_ROOT / "data" / "eval" / "spikes" / "608"

text = str(_HARNESS_ROOT)
if text not in sys.path:
    sys.path.insert(0, text)
