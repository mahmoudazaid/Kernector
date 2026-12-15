"""One-time handoff issue / consume / expire protocol (spike-local)."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from spikes.external_mcp_649.models import HandoffDescriptor, MetadataProvenance


class HandoffStore:
    """Process-local handoff records. Not a production store (#651/#652)."""

    def __init__(self) -> None:
        self._records: dict[str, HandoffDescriptor] = {}
        self._outcomes: dict[str, str] = {}

    def issue(
        self,
        *,
        workspace_id: str,
        user_id: str,
        project_ref: str,
        approved_payload_hash: str,
        metadata_snapshot_ref: str,
        metadata_provenance: MetadataProvenance,
        metadata_fetched_at: datetime,
        capability_tool_key: str,
        capability_snapshot_hash: str,
        destination: str,
        ttl_seconds: int = 900,
        now: datetime | None = None,
        execution_mode: str = "client_mediated",
    ) -> HandoffDescriptor:
        if not capability_snapshot_hash:
            raise ValueError("capability_snapshot_hash_required")
        if execution_mode not in {"client_mediated", "capability_probe"}:
            raise ValueError("invalid_execution_mode")
        current = now or datetime.now(timezone.utc)
        handoff_id = secrets.token_urlsafe(16)
        descriptor = HandoffDescriptor(
            handoff_id=handoff_id,
            workspace_id=workspace_id,
            user_id=user_id,
            project_ref=project_ref,
            approved_payload_hash=approved_payload_hash,
            metadata_snapshot_ref=metadata_snapshot_ref,
            metadata_provenance=metadata_provenance,
            metadata_fetched_at=metadata_fetched_at,
            capability_tool_key=capability_tool_key,
            capability_snapshot_hash=capability_snapshot_hash,
            destination=destination,
            expires_at=current + timedelta(seconds=ttl_seconds),
            execution_mode=execution_mode,  # type: ignore[arg-type]
            consumed=False,
        )
        self._records[handoff_id] = descriptor
        return descriptor

    def get(self, handoff_id: str) -> HandoffDescriptor | None:
        return self._records.get(handoff_id)

    def consume(
        self,
        handoff_id: str,
        *,
        workspace_id: str,
        user_id: str,
        approved_payload_hash: str,
        capability_snapshot_hash: str,
        now: datetime | None = None,
    ) -> HandoffDescriptor:
        """Consume a handoff once. Mismatch / expiry / replay raise ValueError."""
        current = now or datetime.now(timezone.utc)
        record = self._records.get(handoff_id)
        if record is None:
            raise ValueError("handoff_not_found")
        if record.consumed:
            raise ValueError("handoff_already_consumed")
        if record.expires_at <= current:
            raise ValueError("handoff_expired")
        if record.workspace_id != workspace_id or record.user_id != user_id:
            raise ValueError("handoff_identity_mismatch")
        if record.approved_payload_hash != approved_payload_hash:
            raise ValueError("handoff_payload_hash_mismatch")
        if record.capability_snapshot_hash != capability_snapshot_hash:
            raise ValueError("handoff_capability_snapshot_mismatch")
        consumed = HandoffDescriptor(
            handoff_id=record.handoff_id,
            workspace_id=record.workspace_id,
            user_id=record.user_id,
            project_ref=record.project_ref,
            approved_payload_hash=record.approved_payload_hash,
            metadata_snapshot_ref=record.metadata_snapshot_ref,
            metadata_provenance=record.metadata_provenance,
            metadata_fetched_at=record.metadata_fetched_at,
            capability_tool_key=record.capability_tool_key,
            capability_snapshot_hash=record.capability_snapshot_hash,
            destination=record.destination,
            expires_at=record.expires_at,
            execution_mode=record.execution_mode,
            consumed=True,
        )
        self._records[handoff_id] = consumed
        return consumed

    def remember_outcome(self, handoff_id: str, outcome_tag: str) -> None:
        self._outcomes[handoff_id] = outcome_tag

    def prior_outcome(self, handoff_id: str) -> str | None:
        return self._outcomes.get(handoff_id)


def payload_hash(canonical_payload: str) -> str:
    """SHA-256 of a frozen approved payload string."""
    return hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
