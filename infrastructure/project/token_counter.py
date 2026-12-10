"""Character-based token counter for context-bundle budgeting (#673)."""

from __future__ import annotations


class CharacterTokenCounter:
    """Estimate tokens as character count (portable default adapter)."""

    def count(self, text: str) -> int:
        """Return ``len(text)`` as the token estimate."""
        return len(text)
