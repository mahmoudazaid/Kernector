"""Compatibility shim. Canonical module: ``shared.scoring.comparative_metrics``."""

from __future__ import annotations

import sys
from importlib import import_module
from pathlib import Path

_EVAL_ROOT = Path(__file__).resolve().parents[3]
if str(_EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(_EVAL_ROOT))

_impl = import_module('shared.scoring.comparative_metrics')
globals().update({name: getattr(_impl, name) for name in dir(_impl) if not name.startswith('_')})
if hasattr(_impl, '__all__'):
    __all__ = list(_impl.__all__)
