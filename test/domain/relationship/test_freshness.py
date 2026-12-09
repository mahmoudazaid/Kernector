"""Freshness rollup and needs_reconfirmation policy (#376)."""

from __future__ import annotations

from domain.knowledge import SourceReference
from domain.relationship.freshness import (
    EvidenceSupport,
    FreshnessDecision,
    decide_freshness,
)
from domain.relationship.models import (
    ORIGIN_HUMAN_CONFIRMED,
    ORIGIN_INFERRED,
    ORIGIN_PROVIDER_DECLARED,
    VERIFICATION_REJECTED,
    VERIFICATION_UNVERIFIED,
    VERIFICATION_VERIFIED,
)


def _support(
    *,
    source_id: str = "inst/PROJ:PROJ-140",
    source_type: str = "jira",
    extractor_id: str = "jira_explicit_links",
    locator: str = "link=A",
    current: bool = True,
) -> EvidenceSupport:
    return EvidenceSupport(
        source=SourceReference(source_id, source_type),
        extractor_id=extractor_id,
        locator=locator,
        current=current,
    )


def test_remaining_current_evidence_keeps_edge_current() -> None:
    decision = decide_freshness(
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        needs_reconfirmation=False,
        remaining=(_support(),),
        loss="provider_orphan",
    )

    assert decision == FreshnessDecision(
        freshness="current",
        needs_reconfirmation=False,
    )


def test_provider_orphan_with_second_source_stays_current() -> None:
    decision = decide_freshness(
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        needs_reconfirmation=False,
        remaining=(
            _support(source_id="inst/PROJ:PROJ-999", locator="other"),
        ),
        loss="provider_orphan",
    )

    assert decision.freshness == "current"
    assert decision.needs_reconfirmation is False


def test_provider_orphan_without_remaining_evidence_stales_and_flags_human() -> None:
    decision = decide_freshness(
        origin=ORIGIN_HUMAN_CONFIRMED,
        verification=VERIFICATION_VERIFIED,
        needs_reconfirmation=False,
        remaining=(),
        loss="provider_orphan",
    )

    assert decision == FreshnessDecision(
        freshness="stale",
        needs_reconfirmation=True,
    )


def test_source_removed_without_remaining_marks_removed_for_non_human() -> None:
    decision = decide_freshness(
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        needs_reconfirmation=False,
        remaining=(),
        loss="source_removed",
    )

    assert decision == FreshnessDecision(
        freshness="removed",
        needs_reconfirmation=False,
    )


def test_source_removed_human_confirmed_stales_and_flags() -> None:
    decision = decide_freshness(
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        needs_reconfirmation=False,
        remaining=(),
        loss="source_removed",
        human_confirmed=True,
    )

    assert decision == FreshnessDecision(
        freshness="stale",
        needs_reconfirmation=True,
    )


def test_association_loss_stales_and_flags_when_human_confirmed() -> None:
    decision = decide_freshness(
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        needs_reconfirmation=False,
        remaining=(),
        loss="association",
        human_confirmed=True,
    )

    assert decision == FreshnessDecision(
        freshness="stale",
        needs_reconfirmation=True,
    )


def test_rejected_never_auto_verified_or_cleared_by_evidence_return() -> None:
    decision = decide_freshness(
        origin=ORIGIN_INFERRED,
        verification=VERIFICATION_REJECTED,
        needs_reconfirmation=False,
        remaining=(_support(),),
        loss="none",
    )

    assert decision.freshness == "current"
    assert decision.needs_reconfirmation is False
    assert decision.verification == VERIFICATION_REJECTED


def test_flagged_edge_stays_flagged_when_evidence_returns() -> None:
    decision = decide_freshness(
        origin=ORIGIN_HUMAN_CONFIRMED,
        verification=VERIFICATION_VERIFIED,
        needs_reconfirmation=True,
        remaining=(_support(),),
        loss="none",
    )

    assert decision.freshness == "stale"
    assert decision.needs_reconfirmation is True


def test_inferred_without_remaining_evidence_becomes_stale_unverified() -> None:
    decision = decide_freshness(
        origin=ORIGIN_INFERRED,
        verification=VERIFICATION_UNVERIFIED,
        needs_reconfirmation=False,
        remaining=(),
        loss="provider_orphan",
    )

    assert decision.freshness == "stale"
    assert decision.needs_reconfirmation is False
    assert decision.verification == VERIFICATION_UNVERIFIED
