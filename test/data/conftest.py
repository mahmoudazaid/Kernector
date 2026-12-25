"""Put the shared evaluation tree on ``sys.path`` for ``shared.*`` imports."""

from __future__ import annotations

import sys
from pathlib import Path

_EVAL_ROOT = Path(__file__).resolve().parents[2] / "data" / "eval"
_EVAL_TEXT = str(_EVAL_ROOT)
if _EVAL_TEXT not in sys.path:
    sys.path.insert(0, _EVAL_TEXT)
