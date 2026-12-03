"""Opaque ids for custom roles and RBAC audit events (#538)."""

from __future__ import annotations

import uuid


def new_custom_role_id() -> str:
    return f"crole_{uuid.uuid4().hex}"


def new_rbac_audit_event_id() -> str:
    return f"aud_{uuid.uuid4().hex}"
