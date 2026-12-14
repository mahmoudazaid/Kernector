"""CitationResolver port shape (ADR 0020 D1).

Concrete implementations live outside this package (#696).
Uses ``TYPE_CHECKING`` for ``Citation`` so this module does not import
``application.contracts`` at runtime (cycle-safe with contracts → citations).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from application.contracts import Citation


@runtime_checkable
class CitationResolver(Protocol):
    """Shared port for resolving citation navigation / openability.

    Chat and MCP must call this port — no parallel resolvers in presentation.
    """

    def resolve(self, citation: Citation) -> Citation:
        """Return a citation with navigation / URI fields filled from trusted
        provenance. Must not invent locations via an LLM.
        """
        ...
