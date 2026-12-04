"""Opaque ids for RBAC audit events (#538 / #563)."""

from __future__ import annotations

import uuid


def new_rbac_audit_event_id() -> str:
    return f"aud_{uuid.uuid4().hex}"
