"""Outcome recording aligned with #648 CreateOutcome semantics."""

from __future__ import annotations

from spikes.external_mcp_649.models import OutcomeRecord

# Bare client claims must not become verified created without stronger evidence.
_TRUSTWORTHY_CREATED_SOURCES = frozenset(
    {"provider_response", "reconciliation"}
)


def record_handed_off(handoff_id: str) -> OutcomeRecord:
    return OutcomeRecord(tag="handed_off", handoff_id=handoff_id)


def record_client_reported(
    *,
    handoff_id: str,
    claimed_identifier: str | None,
    detail: str | None = None,
) -> OutcomeRecord:
    """Client claim only — never verified success."""
    return OutcomeRecord(
        tag="client_reported",
        identifier=claimed_identifier,
        verification_source=None,
        detail=detail,
        handoff_id=handoff_id,
    )


def record_created(
    *,
    identifier: str,
    verification_source: str,
    handoff_id: str | None = None,
) -> OutcomeRecord:
    """Verified creation. external_client_report alone is rejected."""
    if not identifier:
        raise ValueError("created_requires_identifier")
    if verification_source == "external_client_report":
        raise ValueError("external_client_report_insufficient_for_created")
    if verification_source not in _TRUSTWORTHY_CREATED_SOURCES:
        raise ValueError("untrusted_verification_source")
    return OutcomeRecord(
        tag="created",
        identifier=identifier,
        verification_source=verification_source,
        handoff_id=handoff_id,
    )


def record_failed(*, detail: str, handoff_id: str | None = None) -> OutcomeRecord:
    return OutcomeRecord(tag="failed", detail=detail, handoff_id=handoff_id)


def record_ambiguous(*, detail: str, handoff_id: str | None = None) -> OutcomeRecord:
    return OutcomeRecord(tag="ambiguous", detail=detail, handoff_id=handoff_id)


def elevate_client_report(
    reported: OutcomeRecord,
    *,
    verification_source: str,
) -> OutcomeRecord:
    """Elevate only with trustworthy provider evidence or reconciliation."""
    if reported.tag != "client_reported":
        raise ValueError("elevate_requires_client_reported")
    if not reported.identifier:
        raise ValueError("elevate_requires_identifier")
    return record_created(
        identifier=reported.identifier,
        verification_source=verification_source,
        handoff_id=reported.handoff_id,
    )
