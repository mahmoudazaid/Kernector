"""Compute per-context outcomes for a project context bundle (#675)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass
from itertools import zip_longest

from application.project.resolve import document_scopes
from domain.artifact.models import ArtifactDescriptor
from domain.knowledge import CatalogDocument, CatalogStatus, SourceReference
from domain.ports import DocumentCatalog
from domain.project.context_bundle import ContextBundleItem
from domain.project.context_outcomes import (
    AssociationSyncReport,
    ContextOutcome,
    ContextStatusEntry,
    SyncOutcome,
)
from domain.project.models import AssociationState, SourceAssociation, SourceScope
from domain.project.ports import AssociationSyncStatus, SourceScopeResolver
from domain.project.selection_policy import ContextSelectionPolicy

AssociationsForSource = Callable[
    [SourceReference, str], tuple[SourceAssociation, ...]
]

# Cap interactive assemble scans like catalogue matching (#675 review).
_MAX_DESCRIPTOR_SCAN = 10_000


@dataclass(frozen=True, slots=True)
class ContextEvidenceSignal:
    """Evidence quality observed for one context during assembly."""

    has_current: bool = False
    has_stale: bool = False
    has_unsupported: bool = False


def scope_key(scope: SourceScope) -> tuple[str, str, str]:
    """Stable association scope identity."""
    return (scope.connector_id, scope.scope_kind, scope.scope_value)


def _cheap_scope_admit(source_id: str, scope: SourceScope) -> bool:
    """Provider-neutral structural admit (not substring) when resolvers are absent.

    Matches:
    - exact ``scope_value``
    - ``{value}:…`` / ``…:{value}:…`` (owner/name:path with optional prefix)
    - ``…/{KEY}:{KEY}-{digits}`` keyed scopes without sibling-key collisions
    Folder-style containment needs resolvers via ``document_scopes``.
    """
    value = scope.scope_value
    if not value:
        return False
    if source_id == value:
        return True
    if source_id.startswith(f"{value}:") or f":{value}:" in f":{source_id}":
        return True
    needle = f"/{value}:{value}-"
    marker = f"/{source_id}"
    if needle not in marker:
        return False
    start = source_id.rfind(f"{value}:{value}-")
    if start < 0:
        return False
    suffix = source_id[start + len(f"{value}:{value}-") :]
    return bool(suffix) and suffix.isdecimal()


def _associations_for_scopes(
    confirmed: Sequence[SourceAssociation],
    scopes: set[SourceScope],
) -> tuple[SourceAssociation, ...]:
    return tuple(assoc for assoc in confirmed if assoc.scope in scopes)


def _associations_cheap(
    reference: SourceReference,
    confirmed: Sequence[SourceAssociation],
) -> tuple[SourceAssociation, ...]:
    return tuple(
        assoc
        for assoc in confirmed
        if _cheap_scope_admit(reference.source_id, assoc.scope)
    )


def _cap_matched_round_robin(
    matched: Sequence[tuple[ArtifactDescriptor, tuple[SourceAssociation, ...]]],
    max_descriptors: int,
) -> tuple[
    tuple[tuple[ArtifactDescriptor, tuple[SourceAssociation, ...]], ...],
    bool,
]:
    """Cap matches without letting one source_type hide the rest."""
    if len(matched) <= max_descriptors:
        return tuple(matched), False
    by_type: dict[str, list[tuple[ArtifactDescriptor, tuple[SourceAssociation, ...]]]] = {}
    for item in matched:
        by_type.setdefault(item[0].reference.source_type, []).append(item)
    capped: list[tuple[ArtifactDescriptor, tuple[SourceAssociation, ...]]] = []
    for group in zip_longest(*by_type.values()):
        for item in group:
            if item is None:
                continue
            capped.append(item)
            if len(capped) >= max_descriptors:
                return tuple(capped), True
    return tuple(capped), len(matched) > len(capped)


def confirmed_for_context(
    associations: Sequence[SourceAssociation],
    context: str,
    *,
    classified_scopes: Mapping[tuple[str, str, str], frozenset[str]] | None = None,
) -> tuple[SourceAssociation, ...]:
    """Confirmed associations that provide *context*.

    An association provides a context when it lists the context as a role, or
    when one of its artifacts was classified into that context (ADR 0011 §10.5 /
    §12: classification-derived coverage, not roles alone).
    """
    rows: list[SourceAssociation] = []
    for assoc in associations:
        if assoc.state is not AssociationState.CONFIRMED:
            continue
        if context in assoc.roles:
            rows.append(assoc)
            continue
        if classified_scopes is None:
            continue
        provided = classified_scopes.get(scope_key(assoc.scope), frozenset())
        if context in provided:
            rows.append(assoc)
    return tuple(rows)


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
    classified_scopes: Mapping[tuple[str, str, str], frozenset[str]] | None = None,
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
        confirmed = confirmed_for_context(
            associations, context, classified_scopes=classified_scopes
        )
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
    project_associations: Sequence[SourceAssociation],
    stale_source_keys: set[tuple[str, str]] | None = None,
    max_descriptors: int = _MAX_DESCRIPTOR_SCAN,
    scope_resolvers: Mapping[str, SourceScopeResolver] | None = None,
) -> tuple[
    dict[str, ContextEvidenceSignal],
    dict[tuple[str, str, str], str | None],
    dict[tuple[str, str, str], frozenset[str]],
]:
    """Unsupported signals and classification coverage from project descriptors.

    Cheap id-shaped admits run with no catalog I/O. Connector resolvers run
    only for association kinds that cheap matching did not cover, and only for
    source types whose resolvers declare those kinds — then matches are capped
    before further reads (#675 AC10 / review). Does **not** invent
    ``available``/``stale_only`` from the full index — those come from the
    assembler's included / excluded evidence path.
    """
    confirmed = [
        assoc
        for assoc in project_associations
        if assoc.state is AssociationState.CONFIRMED
    ]
    if not confirmed:
        return {}, {}, {}

    stale_keys = stale_source_keys or set()
    unsupported: set[str] = set()
    diagnostics: dict[tuple[str, str, str], str | None] = {}
    classified: dict[tuple[str, str, str], set[str]] = {}
    resolvers = scope_resolvers or {}

    cheap_matched: list[
        tuple[ArtifactDescriptor, tuple[SourceAssociation, ...]]
    ] = []
    cheap_refs: set[SourceReference] = set()
    for descriptor in descriptors:
        matching = _associations_cheap(descriptor.reference, confirmed)
        if matching:
            cheap_matched.append((descriptor, matching))
            cheap_refs.add(descriptor.reference)

    covered_keys = {
        scope_key(assoc.scope)
        for _descriptor, matching in cheap_matched
        for assoc in matching
    }
    uncovered = [
        assoc for assoc in confirmed if scope_key(assoc.scope) not in covered_keys
    ]

    docs: dict[SourceReference, CatalogDocument | None] = {}
    resolver_matched: list[
        tuple[ArtifactDescriptor, tuple[SourceAssociation, ...]]
    ] = []
    if resolvers and uncovered:
        needed_kinds = {assoc.scope.scope_kind for assoc in uncovered}
        resolver_types = {
            source_type
            for source_type, resolver in resolvers.items()
            if needed_kinds.intersection(resolver.scope_kinds)
        }
        uncovered_set = {assoc.scope for assoc in uncovered}
        with ExitStack() as scan_stack:
            for resolver in resolvers.values():
                enter = getattr(resolver, "scan_identity_cache", None)
                if callable(enter):
                    cm = enter()
                    if isinstance(cm, AbstractContextManager):
                        scan_stack.enter_context(cm)
            for descriptor in descriptors:
                if descriptor.reference in cheap_refs:
                    continue
                if descriptor.reference.source_type not in resolver_types:
                    continue
                doc = catalog.get(descriptor.reference)
                docs[descriptor.reference] = doc
                if doc is None:
                    continue
                matching = tuple(
                    assoc
                    for assoc in _associations_for_scopes(
                        uncovered, set(document_scopes(doc, resolvers))
                    )
                    if assoc.scope in uncovered_set
                )
                if matching:
                    resolver_matched.append((descriptor, matching))

    capped, truncated = _cap_matched_round_robin(
        [*cheap_matched, *resolver_matched], max_descriptors
    )
    if truncated:
        for assoc in confirmed:
            diagnostics.setdefault(scope_key(assoc.scope), "scan_truncated")

    for descriptor, matching in capped:
        if descriptor.reference not in docs:
            docs[descriptor.reference] = catalog.get(descriptor.reference)
        doc = docs[descriptor.reference]
        key = (descriptor.reference.source_type, descriptor.reference.source_id)
        non_current = doc is None or (
            doc.status is not CatalogStatus.READY
            or doc.revision != descriptor.revision
        )
        is_stale = key in stale_keys or non_current
        is_unsupported = descriptor.diagnostic == "unsupported"
        classified_contexts = {
            assignment.context for assignment in descriptor.contexts
        }
        for assoc in matching:
            scope = scope_key(assoc.scope)
            classified.setdefault(scope, set()).update(classified_contexts)
            if is_unsupported:
                diagnostics[scope] = "unsupported"
                if not is_stale:
                    unsupported.update(classified_contexts)

    signals = {
        context: ContextEvidenceSignal(has_unsupported=True)
        for context in unsupported
    }
    classified_scopes = {
        scope: frozenset(contexts) for scope, contexts in classified.items()
    }
    return signals, diagnostics, classified_scopes
