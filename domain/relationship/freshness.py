"""Freshness rollup and needs_reconfirmation policy (#376).

Pure domain helper: given remaining current evidence and a loss kind, decide
edge freshness and whether a human-confirmed edge needs reconfirmation.
Evidence returning never auto-clears ``needs_reconfirmation``. Rejected
verification is never auto-verified.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from domain.knowledge import SourceReference
from domain.relationship.errors import RelationshipInputError
from domain.relationship.models import (
    FRESHNESS_CURRENT,
    FRESHNESS_REMOVED,
    FRESHNESS_STALE,
    ORIGIN_HUMAN_CONFIRMED,
    ORIGIN_INFERRED,
    VERIFICATION_REJECTED,
    VERIFICATION_UNVERIFIED,
    VERIFICATION_VERIFIED,
)

LossKind = Literal["none", "provider_orphan", "source_removed", "association"]


@dataclass(frozen=True, slots=True)
class EvidenceSupport:
    """One remaining evidence observation considered for freshness rollup."""

    source: SourceReference
    extractor_id: str
    locator: str
    current: bool = True


@dataclass(frozen=True, slots=True)
class FreshnessDecision:
    """Result of applying freshness / reconfirmation policy."""

    freshness: str
    needs_reconfirmation: bool
    verification: str | None = None


def _has_current(remaining: tuple[EvidenceSupport, ...]) -> bool:
    return any(item.current for item in remaining)


def decide_freshness(
    *,
    origin: str,
    verification: str,
    needs_reconfirmation: bool,
    remaining: tuple[EvidenceSupport, ...],
    loss: LossKind,
    human_confirmed: bool | None = None,
) -> FreshnessDecision:
    """Compute freshness and reconfirmation flag from remaining evidence.

    ``human_confirmed`` overrides detection when the edge was confirmed via
    human decision while retaining a non-``human_confirmed`` origin (provider
    edges that were confirmed keep origin). When omitted, human confirmation
    is inferred from ``origin == human_confirmed`` or verified human decision
    state with ``verification == verified`` for provider/deterministic edges
    that already carry a confirmation flag path via ``needs_reconfirmation``
    inputs—callers should pass ``human_confirmed=True`` for verified
    human-decided edges.
    """
    if loss not in {"none", "provider_orphan", "source_removed", "association"}:
        raise RelationshipInputError(f"unknown loss kind: {loss}")

    is_human = (
        human_confirmed
        if human_confirmed is not None
        else origin == ORIGIN_HUMAN_CONFIRMED
    )
    has_current = _has_current(remaining)

    # Evidence returning never auto-clears an existing reconfirmation flag.
    if needs_reconfirmation:
        return FreshnessDecision(
            freshness=FRESHNESS_STALE if has_current else FRESHNESS_STALE,
            needs_reconfirmation=True,
            verification=verification if verification == VERIFICATION_REJECTED else None,
        )

    if verification == VERIFICATION_REJECTED:
        if has_current:
            return FreshnessDecision(
                freshness=FRESHNESS_CURRENT,
                needs_reconfirmation=False,
                verification=VERIFICATION_REJECTED,
            )
        return FreshnessDecision(
            freshness=FRESHNESS_STALE,
            needs_reconfirmation=False,
            verification=VERIFICATION_REJECTED,
        )

    if has_current:
        return FreshnessDecision(
            freshness=FRESHNESS_CURRENT,
            needs_reconfirmation=False,
        )

    # No remaining current evidence.
    if loss == "source_removed" and not is_human:
        return FreshnessDecision(
            freshness=FRESHNESS_REMOVED,
            needs_reconfirmation=False,
        )

    if is_human or verification == VERIFICATION_VERIFIED and loss in {
        "provider_orphan",
        "source_removed",
        "association",
    }:
        # Human-confirmed (or verified human path flagged by caller) stays
        # stale + needs reconfirmation rather than removed/deleted.
        if is_human:
            return FreshnessDecision(
                freshness=FRESHNESS_STALE,
                needs_reconfirmation=True,
            )

    if origin == ORIGIN_INFERRED:
        return FreshnessDecision(
            freshness=FRESHNESS_STALE,
            needs_reconfirmation=False,
            verification=VERIFICATION_UNVERIFIED,
        )

    if loss == "provider_orphan":
        return FreshnessDecision(
            freshness=FRESHNESS_STALE,
            needs_reconfirmation=False,
        )

    if loss == "association":
        return FreshnessDecision(
            freshness=FRESHNESS_STALE,
            needs_reconfirmation=False,
        )

    if loss == "none":
        return FreshnessDecision(
            freshness=FRESHNESS_STALE,
            needs_reconfirmation=False,
        )

    return FreshnessDecision(
        freshness=FRESHNESS_REMOVED,
        needs_reconfirmation=False,
    )
