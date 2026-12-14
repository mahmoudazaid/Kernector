"""Temporal leakage guards for #734 evidence cut-offs."""

from __future__ import annotations

from datetime import datetime, timezone


class LeakageError(ValueError):
    """Raised when evidence or GT timestamps violate the cut-off."""


def parse_utc(ts: str) -> datetime:
    """Parse ISO-8601 timestamps; require timezone-aware UTC."""
    raw = ts.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        raise LeakageError(f"timestamp must be timezone-aware: {ts!r}")
    return dt.astimezone(timezone.utc)


def assert_evidence_at_or_before_cutoff(
    *,
    evidence_at: str,
    cutoff_at: str,
    evidence_id: str,
) -> None:
    """Fail closed if any evidence artifact is after the case cut-off."""
    evidence_dt = parse_utc(evidence_at)
    cutoff_dt = parse_utc(cutoff_at)
    if evidence_dt > cutoff_dt:
        raise LeakageError(
            f"evidence {evidence_id!r} at {evidence_at} is after cutoff {cutoff_at}"
        )
