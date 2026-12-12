"""Citation assembly and navigation contracts (ADR 0020).

``build_citations`` is lazy-loaded via PEP 562 so
``application.contracts`` can import location/navigation/parent submodules
without pulling ``build`` (and its ``Citation`` import) during package init.
"""

from __future__ import annotations

from typing import Any

__all__ = ["build_citations"]


def __getattr__(name: str) -> Any:
    if name == "build_citations":
        from application.citations.build import build_citations as _build

        return _build
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
