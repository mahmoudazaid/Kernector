"""Wire AuditEventStore to SQLite (#450)."""

from __future__ import annotations

from domain.auth.ports import AuditEventStore
from infrastructure.auth.sql_audit_store import SqlAuditEventStore
from infrastructure.config import Settings


def build_audit_event_store(settings: Settings) -> AuditEventStore:
    """Return a fresh SQL-backed workspace audit store for *settings*."""
    return SqlAuditEventStore(settings.auth.sql_path)
