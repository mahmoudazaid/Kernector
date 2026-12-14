"""Per-context outcome precedence and status assembly (#675)."""

from __future__ import annotations

from domain.project.context_outcomes import ContextOutcome, SyncOutcome
from domain.project.models import AssociationState, SourceAssociation, SourceScope
from domain.project.ports import AssociationSyncStatus
from domain.project.selection_policy import ContextRoleBudget, ContextSelectionPolicy
from application.project.context_status import (
    ContextEvidenceSignal,
    build_context_status,
    outcome_for,
)


def _scope(value: str = "PROJ") -> SourceScope:
    return SourceScope(
        connector_id="jira-1",
        scope_kind="project_key",
        scope_value=value,
    )


def _assoc(
    *roles: str,
    value: str = "PROJ",
    state: AssociationState = AssociationState.CONFIRMED,
) -> SourceAssociation:
    return SourceAssociation(
        project_id="prj_proj",
        scope=_scope(value),
        roles=roles or ("business",),
        state=state,
        evidence=(),
        created_by="alice",
        version=1,
    )


def test_precedence_excluded_by_purpose_wins() -> None:
    assert (
        outcome_for(
            excluded_by_purpose=True,
            confirmed=(_assoc("business"),),
            signal=ContextEvidenceSignal(has_current=True),
        )
        is ContextOutcome.EXCLUDED_BY_PURPOSE
    )


def test_precedence_not_associated_before_available() -> None:
    assert (
        outcome_for(
            excluded_by_purpose=False,
            confirmed=(),
            signal=ContextEvidenceSignal(has_current=True),
        )
        is ContextOutcome.NOT_ASSOCIATED
    )


def test_precedence_available_over_stale_and_unsupported() -> None:
    assert (
        outcome_for(
            excluded_by_purpose=False,
            confirmed=(_assoc("business"),),
            signal=ContextEvidenceSignal(
                has_current=True, has_stale=True, has_unsupported=True
            ),
        )
        is ContextOutcome.AVAILABLE
    )


def test_precedence_stale_only_over_unsupported() -> None:
    assert (
        outcome_for(
            excluded_by_purpose=False,
            confirmed=(_assoc("business"),),
            signal=ContextEvidenceSignal(has_stale=True, has_unsupported=True),
        )
        is ContextOutcome.STALE_ONLY
    )


def test_precedence_unsupported_then_empty() -> None:
    assert (
        outcome_for(
            excluded_by_purpose=False,
            confirmed=(_assoc("business"),),
            signal=ContextEvidenceSignal(has_unsupported=True),
        )
        is ContextOutcome.UNSUPPORTED
    )
    assert (
        outcome_for(
            excluded_by_purpose=False,
            confirmed=(_assoc("business"),),
            signal=ContextEvidenceSignal(),
        )
        is ContextOutcome.EMPTY
    )


def test_build_status_mixed_associations_overall_available() -> None:
    """Current usable evidence wins; per-association diagnostics stay visible."""
    assoc_current = _assoc("business", value="CUR")
    assoc_stale = _assoc("business", value="OLD")
    statuses = build_context_status(
        policy=None,
        vocabulary_contexts=("business", "api_contract"),
        associations=(assoc_current, assoc_stale),
        sync_statuses=(
            AssociationSyncStatus(
                scope=assoc_current.scope,
                last_synced_at=None,
                revision="r2",
                last_sync_outcome=SyncOutcome.SUCCEEDED,
            ),
            AssociationSyncStatus(
                scope=assoc_stale.scope,
                last_synced_at=None,
                revision="r1",
                last_sync_outcome=SyncOutcome.SUCCEEDED,
            ),
        ),
        signals={"business": ContextEvidenceSignal(has_current=True, has_stale=True)},
        diagnostics_by_scope={
            ("jira-1", "project_key", "OLD"): "stale",
        },
    )
    entry = statuses["business"]
    assert entry.status is ContextOutcome.AVAILABLE
    assert len(entry.associations) == 2
    by_value = {row.scope.scope_value: row for row in entry.associations}
    assert by_value["CUR"].diagnostic is None
    assert by_value["OLD"].diagnostic == "stale"
    assert statuses["api_contract"].status is ContextOutcome.NOT_ASSOCIATED
    assert statuses["api_contract"].associations == ()


def test_build_status_purpose_exclusion() -> None:
    policy = ContextSelectionPolicy(
        purpose="coverage_gap",
        contexts={
            "testing": ContextRoleBudget(evidence_roles=("anchor", "verified")),
            "business": ContextRoleBudget(evidence_roles=()),
        },
    )
    statuses = build_context_status(
        policy=policy,
        vocabulary_contexts=("business", "testing"),
        associations=(_assoc("business", "testing"),),
        sync_statuses=(),
        signals={
            "business": ContextEvidenceSignal(has_current=True),
            "testing": ContextEvidenceSignal(has_current=True),
        },
    )
    assert statuses["testing"].status is ContextOutcome.AVAILABLE
    assert statuses["business"].status is ContextOutcome.EXCLUDED_BY_PURPOSE


def test_build_status_only_stale_and_only_unsupported() -> None:
    statuses = build_context_status(
        policy=None,
        vocabulary_contexts=("business", "api_contract"),
        associations=(
            _assoc("business"),
            _assoc("api_contract", value="API"),
        ),
        sync_statuses=(),
        signals={
            "business": ContextEvidenceSignal(has_stale=True),
            "api_contract": ContextEvidenceSignal(has_unsupported=True),
        },
    )
    assert statuses["business"].status is ContextOutcome.STALE_ONLY
    assert statuses["api_contract"].status is ContextOutcome.UNSUPPORTED


def test_build_status_associated_empty() -> None:
    statuses = build_context_status(
        policy=None,
        vocabulary_contexts=("business",),
        associations=(_assoc("business"),),
        sync_statuses=(),
        signals={},
    )
    assert statuses["business"].status is ContextOutcome.EMPTY
