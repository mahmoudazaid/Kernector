"""Isolate #734 harness imports without a top-level spikes package."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_EVAL_ROOT = _REPO_ROOT / "data" / "eval"
_HARNESS_ROOT = _EVAL_ROOT / "spikes" / "734"
_SPIKE_DOCS = _REPO_ROOT / "docs" / "spikes" / "734-planning-time-change-impact"

for path in (_EVAL_ROOT, _HARNESS_ROOT, _SPIKE_DOCS):
    text = str(path)
    if text not in sys.path:
        sys.path.insert(0, text)
