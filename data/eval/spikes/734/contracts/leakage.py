"""Temporal leakage guards for #734 evidence cut-offs."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo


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


def _format_utc_z(dt: datetime) -> str:
    """Serialize a timezone-aware datetime as UTC ``...Z``, keeping sub-seconds."""
    return (
        dt.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def attach_corpus_timezone(ts: str, corpus_timezone: str) -> str:
    """Attach the declared corpus timezone to a naive ISO-8601 timestamp.

    Timezone-aware inputs keep full precision (normalized to UTC ``...Z``).
    Naive inputs are interpreted in ``corpus_timezone`` and returned as UTC.
    """
    raw = ts.strip()
    if not raw:
        raise LeakageError("timestamp must be non-empty")
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is not None:
        return _format_utc_z(dt)
    if not corpus_timezone or not str(corpus_timezone).strip():
        raise LeakageError("corpus_timezone is required to interpret naive timestamps")
    try:
        tz = ZoneInfo(str(corpus_timezone).strip())
    except Exception as exc:  # ZoneInfoNotFoundError and aliases
        raise LeakageError(f"unknown corpus_timezone: {corpus_timezone!r}") from exc
    aware = dt.replace(tzinfo=tz).astimezone(timezone.utc)
    return _format_utc_z(aware)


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
