"""Shared AI Defaults eligibility predicate (#533).

Diagnostics listing may include unavailable/unverified models. Defaults
selection and save validation must use this same predicate.
"""

from __future__ import annotations

from typing import Literal

from domain.providers.model_capabilities import CapabilityStatus, ModelAvailability

DefaultsPurpose = Literal["chat", "embedding", "judge"]


def is_eligible_for_default(
    *,
    connection_status: str,
    model_enabled: bool,
    model_availability: ModelAvailability,
    capability_status: CapabilityStatus,
    supports_chat: bool,
    supports_embedding: bool,
    purpose: DefaultsPurpose,
) -> bool:
    """Return True when a model may be selected or saved as a purpose default."""
    if connection_status != "active":
        return False
    if not model_enabled:
        return False
    if model_availability != "available":
        return False
    if capability_status != "verified":
        return False
    if purpose in {"chat", "judge"}:
        return supports_chat
    return supports_embedding


def default_pair_requires_attention(
    *,
    provider: str | None,
    model_id: str | None,
    purpose: DefaultsPurpose,
    connection_status: str | None,
    model_enabled: bool | None,
    model_availability: ModelAvailability | None,
    capability_status: CapabilityStatus | None,
    supports_chat: bool | None,
    supports_embedding: bool | None,
    model_present: bool,
) -> bool:
    """True when a stored default is unfit after a complete successful refresh."""
    if provider is None and model_id is None:
        return False
    if provider is None or model_id is None:
        return True
    if not model_present or connection_status is None:
        return True
    return not is_eligible_for_default(
        connection_status=connection_status,
        model_enabled=bool(model_enabled),
        model_availability=model_availability or "unavailable",
        capability_status=capability_status or "unverified",
        supports_chat=bool(supports_chat),
        supports_embedding=bool(supports_embedding),
        purpose=purpose,
    )
