"""Compute per-context outcomes for a project context bundle (#675)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from domain.artifact.models import ArtifactDescriptor
from domain.knowledge import CatalogStatus, SourceReference
from domain.ports import DocumentCatalog
from domain.project.context_bundle import ContextBundleItem
from domain.project.context_outcomes import (
    AssociationSyncReport,
    ContextOutcome,
    ContextStatusEntry,
    SyncOutcome,
)
from domain.project.models import AssociationState, SourceAssociation, SourceScope
from domain.project.ports import AssociationSyncStatus
from domain.project.selection_policy import ContextSelectionPolicy

AssociationsForSource = Callable[
    [SourceReference, str], tuple[SourceAssociation, ...]
]


@dataclass(frozen=True, slots=True)
class ContextEvidenceSignal:
    """Evidence quality observed for one context during assembly."""

    has_current: bool = False
    has_stale: bool = False
    has_unsupported: bool = False


def scope_key(scope: SourceScope) -> tuple[str, str, str]:
    """Stable association scope identity."""
    return (scope.connector_id, scope.scope_kind, scope.scope_value)


def confirmed_for_context(
    associations: Sequence[SourceAssociation], context: str
) -> tuple[SourceAssociation, ...]:
    """Confirmed associations that declare *context* as a role."""
    return tuple(
        assoc
        for assoc in associations
        if assoc.state is AssociationState.CONFIRMED and context in assoc.roles
    )


def outcome_for(
    *,
    excluded_by_purpose: bool,
    confirmed: Sequence[SourceAssociation],
    signal: ContextEvidenceSignal,
) -> ContextOutcome:
    """Apply locked precedence (#675).

    ``excluded_by_purpose`` → ``not_associated`` → ``available`` →
    ``stale_only`` → ``unsupported`` → ``empty``.
    """
    if excluded_by_purpose:
        return ContextOutcome.EXCLUDED_BY_PURPOSE
    if not confirmed:
        return ContextOutcome.NOT_ASSOCIATED
    if signal.has_current:
        return ContextOutcome.AVAILABLE
    if signal.has_stale:
        return ContextOutcome.STALE_ONLY
    if signal.has_unsupported:
        return ContextOutcome.UNSUPPORTED
    return ContextOutcome.EMPTY


def _association_reports(
    confirmed: Sequence[SourceAssociation],
    sync_by_scope: Mapping[tuple[str, str, str], AssociationSyncStatus],
    diagnostics_by_scope: Mapping[tuple[str, str, str], str | None],
) -> tuple[AssociationSyncReport, ...]:
    rows: list[AssociationSyncReport] = []
    for assoc in sorted(confirmed, key=lambda a: scope_key(a.scope)):
        key = scope_key(assoc.scope)
        sync = sync_by_scope.get(key)
        rows.append(
            AssociationSyncReport(
                scope=assoc.scope,
                last_synced_at=None if sync is None else sync.last_synced_at,
                revision=None if sync is None else sync.revision,
                last_sync_outcome=(
                    SyncOutcome.UNKNOWN if sync is None else sync.last_sync_outcome
                ),
                diagnostic=diagnostics_by_scope.get(key),
            )
        )
    return tuple(rows)


def build_context_status(
    *,
    policy: ContextSelectionPolicy | None,
    vocabulary_contexts: Sequence[str],
    associations: Sequence[SourceAssociation],
    sync_statuses: Sequence[AssociationSyncStatus],
    signals: Mapping[str, ContextEvidenceSignal],
    diagnostics_by_scope: Mapping[tuple[str, str, str], str | None] | None = None,
) -> dict[str, ContextStatusEntry]:
    """Return one status entry per reported context."""
    contexts = (
        tuple(policy.contexts.keys())
        if policy is not None
        else tuple(vocabulary_contexts)
    )
    sync_map = {scope_key(report.scope): report for report in sync_statuses}
    diag = diagnostics_by_scope or {}
    result: dict[str, ContextStatusEntry] = {}
    for context in contexts:
        excluded = False
        if policy is not None:
            roles = policy.roles_for(context)
            excluded = roles is not None and len(roles) == 0
        confirmed = confirmed_for_context(associations, context)
        signal = signals.get(context, ContextEvidenceSignal())
        status = outcome_for(
            excluded_by_purpose=excluded,
            confirmed=confirmed,
            signal=signal,
        )
        reports = (
            ()
            if status is ContextOutcome.NOT_ASSOCIATED
            else _association_reports(confirmed, sync_map, diag)
        )
        result[context] = ContextStatusEntry(
            context=context,
            status=status,
            associations=reports,
        )
    return result


def merge_signals(
    *parts: Mapping[str, ContextEvidenceSignal],
) -> dict[str, ContextEvidenceSignal]:
    """OR-merge evidence flags across assemblers stages."""
    merged: dict[str, ContextEvidenceSignal] = {}
    contexts = {context for part in parts for context in part}
    for context in contexts:
        has_current = any(
            part.get(context, ContextEvidenceSignal()).has_current for part in parts
        )
        has_stale = any(
            part.get(context, ContextEvidenceSignal()).has_stale for part in parts
        )
        has_unsupported = any(
            part.get(context, ContextEvidenceSignal()).has_unsupported for part in parts
        )
        merged[context] = ContextEvidenceSignal(
            has_current=has_current,
            has_stale=has_stale,
            has_unsupported=has_unsupported,
        )
    return merged


def signals_from_included_items(
    items: Sequence[ContextBundleItem],
) -> dict[str, ContextEvidenceSignal]:
    """Contexts present on included bundle items have current evidence."""
    signals: dict[str, ContextEvidenceSignal] = {}
    for item in items:
        for membership in item.context_evidence:
            signals[membership.context] = ContextEvidenceSignal(has_current=True)
    return signals


def collect_project_descriptor_signals(
    *,
    descriptors: Sequence[ArtifactDescriptor],
    catalog: DocumentCatalog,
    associations_for: AssociationsForSource,
    project_id: str,
    stale_source_keys: set[tuple[str, str]],
) -> tuple[
    dict[str, ContextEvidenceSignal],
    dict[tuple[str, str, str], str | None],
]:
    """Signals from project-visible descriptors (including excluded-as-stale)."""
    current: set[str] = set()
    stale: set[str] = set()
    unsupported: set[str] = set()
    diagnostics: dict[tuple[str, str, str], str | None] = {}

    for descriptor in descriptors:
        associations = associations_for(descriptor.reference, project_id)
        confirmed = [
            assoc
            for assoc in associations
            if assoc.state is AssociationState.CONFIRMED
        ]
        if not confirmed:
            continue
        key = (descriptor.reference.source_type, descriptor.reference.source_id)
        doc = catalog.get(descriptor.reference)
        non_current = doc is None or (
            doc.status is not CatalogStatus.READY
            or doc.revision != descriptor.revision
        )
        is_stale = key in stale_source_keys or non_current
        is_unsupported = descriptor.diagnostic == "unsupported"
        for assoc in confirmed:
            scope = scope_key(assoc.scope)
            if is_unsupported:
                diagnostics[scope] = "unsupported"
            for assignment in descriptor.contexts:
                context = assignment.context
                if is_unsupported and not is_stale:
                    unsupported.add(context)
                elif is_stale:
                    stale.add(context)
                else:
                    current.add(context)

    signals = {
        context: ContextEvidenceSignal(
            has_current=context in current,
            has_stale=context not in current and context in stale,
            has_unsupported=(
                context not in current
                and context not in stale
                and context in unsupported
            ),
        )
        for context in current | stale | unsupported
    }
    return signals, diagnostics
