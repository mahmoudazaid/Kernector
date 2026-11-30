"""Credential probe outcomes for Workspace AI Settings (#465)."""

from __future__ import annotations

from enum import StrEnum


class ProbeOutcome(StrEnum):
    """Internal probe result values (JSON uses hyphenated forms)."""

    CONFIGURED = "configured"
    INVALID_KEY = "invalid_key"
    UNAVAILABLE = "unavailable"

    def to_json(self) -> str:
        """Return the wire representation for HTTP responses."""
        if self is ProbeOutcome.INVALID_KEY:
            return "invalid-key"
        return self.value


def probe_outcome_from_json(value: str) -> ProbeOutcome:
    """Parse a wire outcome string into ``ProbeOutcome``."""
    if value == "invalid-key":
        return ProbeOutcome.INVALID_KEY
    return ProbeOutcome(value)
