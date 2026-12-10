"""Character-based token counter for context-bundle budgeting (#673)."""

from __future__ import annotations

import math


class CharacterTokenCounter:
    """Estimate tokens as about four characters each (portable default)."""

    def count(self, text: str) -> int:
        """Return ``ceil(len(text) / 4)`` as the token estimate."""
        if not text:
            return 0
        return math.ceil(len(text) / 4)
