"""Assemble a deterministic project context bundle (#673 / ADR 0011 §7)."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass, field, replace
from typing import Protocol

from application.artifact.lookup import LookupArtifacts
from application.contracts import RetrieveRequest, RetrieveResponse
from application.errors import ApplicationValidationError, InputRejectedError
from application.input_safety import reject_unsafe_query
from application.project.components import _resolve_in_project
from application.project.conflict_scope_builder import ConflictScopeBuilder
from application.project.context_status import (
    ContextEvidenceSignal,
    build_context_status,
    collect_project_descriptor_signals,
    merge_signals,
    scope_key,
    signals_from_included_items,
)
from application.project.detect_structural_conflicts import (
    detect_structural_conflicts,
)
from application.project.resolve import document_scopes, scope_token
from application.project.resolve_conflict_labels import label_conflict_resolutions
from application.relationship.list import (
    ListArtifactRelationships,
    RelationshipView,
    _is_invalidated_revision,
)
from domain.artifact.models import ArtifactDescriptor, ArtifactRef
from domain.artifact.ports import ArtifactIndex
from domain.knowledge import CatalogDocument, CatalogStatus, ChunkPage, SourceReference
from domain.ports import DocumentCatalog
from domain.project.access import ProjectAccessCaller
from domain.project.context_bundle import (
    BUILT_IN_PURPOSE_ANSWER,
    DEFAULT_SECTION_WEIGHTS,
    DEPENDENCY_INFERRED,
    DEPENDENCY_VERIFIED,
    EXCLUDED_CROSS_PROJECT,
    EXCLUDED_NON_CURRENT,
    EXCLUDED_REMOVED,
    EXCLUDED_STALE,
    EXCLUDED_UNRESOLVED,
    HISTORY_NOT_AVAILABLE,
    MEMORY_ABSENT,
    MEMORY_EMPTY,
    SECTION_ANCHORS,
    SECTION_APPROVED_MEMORY,
    SECTION_COMPONENT_DEPENDENCIES,
    SECTION_INFERRED_RELATED,
    SECTION_RETRIEVED_EVIDENCE,
    SECTION_VERIFIED_RELATED,
    ComponentDependency,
    ContextBundleItem,
    ContextBundleTrace,
    ContextEvidenceMembership,
    ContextGroupEntry,
    ExcludedCounts,
    ProjectContextBundle,
    item_identity_key,
)
from domain.project.errors import ProjectAccessDeniedError
from domain.project.models import (
    AssociationState,
    ComponentResolutionStatus,
    ProjectComponent,
    SourceAssociation,
    SourceScope,
)
from domain.project.ports import (
    ApprovedMemoryPort,
    ContextVocabulary,
    SourceScopeResolver,
    SyncStatusPort,
    TokenCounter,
)
from domain.project.selection_policy import (
    ContextSelectionPolicy,
    ContextSelectionPolicyRegistry,
)
from domain.relationship.errors import ArtifactNotVisibleError
from domain.relationship.models import (
    FRESHNESS_CURRENT,
    FRESHNESS_REMOVED,
    FRESHNESS_STALE,
    VERIFICATION_REJECTED,
    VERIFICATION_UNVERIFIED,
    VERIFICATION_VERIFIED,
    Relationship,
    UnresolvedKey,
)

_KNOWN_SECTION_WEIGHTS = frozenset(DEFAULT_SECTION_WEIGHTS)
_DEFAULT_RETRIEVAL_LIMIT = 8
# Bound dependency budget citations so one well-supported pair stays cheap.
_DEPENDENCY_CITATION_ID_LIMIT = 8
# Core-owned assertion labels only (ADR 0011 §3: pack labels stay opaque).
_CORE_ASSERTION_RANK: Mapping[str, int] = {
    "related": 0,
    "candidate": 1,
    "retrieved_only": 2,
}

ProjectReadCheck = Callable[[ProjectAccessCaller, str], bool]
AssociationsForSource = Callable[
    [SourceReference, str], tuple[SourceAssociation, ...]
]
AssociationsForProject = Callable[[str], tuple[SourceAssociation, ...]]
ListProjectRelationships = Callable[[str], tuple[Relationship, ...]]
ComponentsForProject = Callable[[str], tuple[ProjectComponent, ...]]
ComponentIdsForSource = Callable[[SourceReference], tuple[str, ...]]


class RetrieveKnowledgeProtocol(Protocol):
    """Model-free retrieval seam for context assembly (#673)."""

    def execute(self, request: RetrieveRequest) -> RetrieveResponse: ...


class SourceChunkReader(Protocol):
    """Narrow read of stored source text for bundle items."""

    def list_source_chunks(
        self,
        reference: SourceReference,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> ChunkPage: ...


@dataclass
class _DependencyLookupCache:
    """Per-request snapshot of dependency reads.

    When scope resolvers are wired, descriptors, catalog rows, project
    associations and components are loaded once and reused. Document scopes
    are resolved once per reference. The collect path enters each resolver's
    ``scan_identity_cache()`` so Drive identity lists load once per request.
    Otherwise the cache falls back to per-source ports, still memoized per
    distinct ``SourceReference``.

    Args:
        assembler (AssembleProjectContext): Use case that owns the ports.
        project_id (str): Trusted project being assembled.
    """

    assembler: AssembleProjectContext
    project_id: str
    descriptors: dict[SourceReference, ArtifactDescriptor | None] = field(
        default_factory=dict
    )
    associations: dict[
        tuple[SourceReference, str], tuple[SourceAssociation, ...]
    ] = field(default_factory=dict)
    live_ids: dict[SourceReference, tuple[str, ...]] = field(
        default_factory=dict
    )
    catalog_documents: dict[SourceReference, CatalogDocument | None] = field(
        default_factory=dict
    )
    document_scopes_by_ref: dict[SourceReference, tuple[SourceScope, ...]] = (
        field(default_factory=dict)
    )
    bulk: bool = False
    project_associations: tuple[SourceAssociation, ...] = ()
    confirmed_scopes: frozenset[SourceScope] = field(
        default_factory=frozenset
    )
    components: Mapping[str, ProjectComponent] = field(default_factory=dict)

    def preload(
        self,
        *,
        descriptors: Sequence[ArtifactDescriptor] | None,
        project_associations: Sequence[SourceAssociation] | None,
        components: Mapping[str, ProjectComponent],
    ) -> None:
        """Load bulk maps when resolvers can resolve scopes in memory.

        Args:
            descriptors (Sequence[ArtifactDescriptor] | None): Workspace
                descriptors already loaded for this request.
            project_associations (Sequence[SourceAssociation] | None): Project
                associations already loaded for this request.
            components (Mapping[str, ProjectComponent]): Current project
                components keyed by id.
        """
        self.components = components
        if not self.assembler._scope_resolvers:
            return
        loaded_descriptors = (
            tuple(descriptors)
            if descriptors is not None
            else self.assembler._index.list_for_scope()
        )
        for descriptor in loaded_descriptors:
            self.descriptors[descriptor.reference] = descriptor
        for document in self.assembler._catalog.all():
            self.catalog_documents[document.reference] = document
        associations = (
            tuple(project_associations)
            if project_associations is not None
            else self.assembler._associations_for_project(self.project_id)
        )
        self.project_associations = associations
        self.confirmed_scopes = frozenset(
            association.scope
            for association in associations
            if association.state is AssociationState.CONFIRMED
            and association.project_id == self.project_id
        )
        self.bulk = True

    def descriptor(
        self, reference: SourceReference
    ) -> ArtifactDescriptor | None:
        """Return the indexed descriptor for *reference*, once per request."""
        if reference not in self.descriptors:
            if self.bulk:
                self.descriptors[reference] = None
            else:
                self.descriptors[reference] = self.assembler._index.get(
                    reference
                )
        return self.descriptors[reference]

    def associations_for(
        self, reference: SourceReference, project_id: str
    ) -> tuple[SourceAssociation, ...]:
        """Return project associations for *reference*, once per request."""
        key = (reference, project_id)
        if key not in self.associations:
            if self.bulk:
                self.associations[key] = self._bulk_associations(
                    reference, project_id
                )
            else:
                self.associations[key] = self.assembler._associations_for(
                    reference, project_id
                )
        return self.associations[key]

    def component_ids(
        self, reference: SourceReference
    ) -> tuple[str, ...]:
        """Return live component ids for *reference*, once per request."""
        if reference not in self.live_ids:
            if self.bulk:
                self.live_ids[reference] = self._bulk_component_ids(reference)
            elif self.assembler._component_ids_for is None:
                self.live_ids[reference] = ()
            else:
                self.live_ids[reference] = self.assembler._component_ids_for(
                    reference
                )
        return self.live_ids[reference]

    def catalog_document(
        self, reference: SourceReference
    ) -> CatalogDocument | None:
        """Return the catalog document for *reference*, once per request."""
        if reference not in self.catalog_documents:
            if self.bulk:
                self.catalog_documents[reference] = None
            else:
                self.catalog_documents[reference] = self.assembler._catalog.get(
                    reference
                )
        return self.catalog_documents[reference]

    def scopes_for(
        self, reference: SourceReference
    ) -> tuple[SourceScope, ...]:
        """Return document scopes for *reference*, once per request."""
        if reference not in self.document_scopes_by_ref:
            document = self.catalog_document(reference)
            if document is None:
                self.document_scopes_by_ref[reference] = ()
            else:
                self.document_scopes_by_ref[reference] = document_scopes(
                    document, self.assembler._scope_resolvers
                )
        return self.document_scopes_by_ref[reference]

    def _bulk_associations(
        self, reference: SourceReference, project_id: str
    ) -> tuple[SourceAssociation, ...]:
        scopes = set(self.scopes_for(reference))
        if not scopes:
            return ()
        return tuple(
            association
            for association in self.project_associations
            if association.project_id == project_id
            and association.state is AssociationState.CONFIRMED
            and association.scope in scopes
        )

    def _bulk_component_ids(
        self, reference: SourceReference
    ) -> tuple[str, ...]:
        document = self.catalog_document(reference)
        if document is None:
            return ()
        resolver = self.assembler._scope_resolvers.get(
            str(document.reference.source_type)
        )
        if resolver is None:
            return ()
        scopes = set(self.scopes_for(reference))
        if not scopes:
            return ()
        path = resolver.path_for(document)
        members = [
            (member, component.component_id)
            for component in self.components.values()
            for member in component.members
            if member.scope in scopes and member.scope in self.confirmed_scopes
        ]
        status, component_ids = _resolve_in_project(members, path)
        if status is ComponentResolutionStatus.RESOLVED:
            return component_ids
        return ()


@dataclass(frozen=True, slots=True)
class AssembleProjectContextRequest:
    """Input for :class:`AssembleProjectContext`."""

    project_id: str
    caller: ProjectAccessCaller
    anchors: tuple[str, ...] = ()
    query: str = ""
    purpose: str = BUILT_IN_PURPOSE_ANSWER
    token_budget: int = 4_000
    include_inferred: bool = False
    include_history: bool = False
    section_weights: Mapping[str, float] | None = None
    contexts: tuple[str, ...] = ()


@dataclass
class _ExclusionTally:
    reasons: dict[str, int] = field(default_factory=dict)
    counted_relationship_ids: set[str] = field(default_factory=set)

    def add(self, reason: str, count: int = 1) -> None:
        self.reasons[reason] = self.reasons.get(reason, 0) + count

    def add_for_relationship(self, relationship_id: str, reason: str) -> None:
        """Count *reason* once per relationship across one-hop and two-hop."""
        if relationship_id in self.counted_relationship_ids:
            return
        self.counted_relationship_ids.add(relationship_id)
        self.add(reason)

    def freeze(self) -> ExcludedCounts:
        return ExcludedCounts(reasons=dict(sorted(self.reasons.items())))


class AssembleProjectContext:
    """Build an ephemeral, project-scoped context bundle (#673 / #674 / #676).

    Args:
        read_check (ProjectReadCheck): ``project.read`` gate; denial skips ports.
        lookup (LookupArtifacts): Exact-key artifact lookup.
        list_relationships (ListArtifactRelationships): Per-artifact one-hop listing.
        retrieve (RetrieveKnowledgeProtocol): Model-free retrieval.
        token_counter (TokenCounter): Deterministic budget costs.
        index (ArtifactIndex): Descriptor cache including persisted membership.
        catalog (DocumentCatalog): Live catalog rows.
        chunk_reader (SourceChunkReader): Stored source text.
        associations_for (AssociationsForSource): Confirmed project associations.
        memory (ApprovedMemoryPort | None): Optional approved memory.
        max_input_length (int): Query/anchor safety bound.
        policies (ContextSelectionPolicyRegistry | None): Purpose policies.
        associations_for_project (AssociationsForProject | None): Project associations.
        vocabulary (ContextVocabulary | None): Declared contexts.
        sync_status (SyncStatusPort | None): Per-association sync outcomes.
        scope_resolvers (Mapping[str, SourceScopeResolver] | None): Scope resolvers.
        list_project_relationships (ListProjectRelationships | None): Store listing
            of every relationship row for the trusted project.
        components_for_project (ComponentsForProject | None): Current project
            components used for names and current identifiers.
        component_ids_for (ComponentIdsForSource | None): Live membership ids.
    """

    def __init__(
        self,
        *,
        read_check: ProjectReadCheck,
        lookup: LookupArtifacts,
        list_relationships: ListArtifactRelationships,
        retrieve: RetrieveKnowledgeProtocol,
        token_counter: TokenCounter,
        index: ArtifactIndex,
        catalog: DocumentCatalog,
        chunk_reader: SourceChunkReader,
        associations_for: AssociationsForSource,
        memory: ApprovedMemoryPort | None = None,
        max_input_length: int = 10_000,
        policies: ContextSelectionPolicyRegistry | None = None,
        associations_for_project: AssociationsForProject | None = None,
        vocabulary: ContextVocabulary | None = None,
        sync_status: SyncStatusPort | None = None,
        scope_resolvers: Mapping[str, SourceScopeResolver] | None = None,
        list_project_relationships: ListProjectRelationships | None = None,
        components_for_project: ComponentsForProject | None = None,
        component_ids_for: ComponentIdsForSource | None = None,
    ) -> None:
        self._read_check = read_check
        self._lookup = lookup
        self._list_relationships = list_relationships
        self._retrieve = retrieve
        self._token_counter = token_counter
        self._index = index
        self._catalog = catalog
        self._chunk_reader = chunk_reader
        self._associations_for = associations_for
        self._memory = memory
        self._max_input_length = max_input_length
        self._policies = policies or ContextSelectionPolicyRegistry(policies={})
        self._associations_for_project = associations_for_project or (
            lambda _project_id: ()
        )
        self._vocabulary = vocabulary
        self._sync_status = sync_status
        self._scope_resolvers = scope_resolvers or {}
        self._list_project_relationships = list_project_relationships
        self._components_for_project = components_for_project
        self._component_ids_for = component_ids_for

    def execute(
        self, request: AssembleProjectContextRequest
    ) -> ProjectContextBundle:
        """Assemble the bundle; deny before any port work when unauthorized."""
        if not self._read_check(request.caller, request.project_id):
            raise ProjectAccessDeniedError("project not found")
        self._validate_request(request)

        steps: list[str] = ["access_granted"]
        excluded = _ExclusionTally()
        evidence_signals: dict[str, ContextEvidenceSignal] = {}
        diagnostics_by_scope: dict[tuple[str, str, str], str | None] = {}
        relationship_views: list[RelationshipView] = []
        history_status = (
            HISTORY_NOT_AVAILABLE if request.include_history else None
        )

        policy = self._resolve_policy(request.purpose)

        anchors, unresolved = self._resolve_anchors(
            request,
            evidence_signals=evidence_signals,
            diagnostics_by_scope=diagnostics_by_scope,
        )
        steps.append("anchors_resolved")
        verified, inferred = self._collect_one_hop(
            request.project_id,
            anchors,
            policy=policy,
            include_inferred=request.include_inferred,
            excluded=excluded,
            evidence_signals=evidence_signals,
            diagnostics_by_scope=diagnostics_by_scope,
            relationship_views=relationship_views,
        )
        steps.append("relationships_listed")

        if policy is not None and policy.two_hop_paths:
            verified, inferred = self._collect_declared_two_hop(
                request.project_id,
                anchors,
                policy=policy,
                verified=verified,
                inferred=inferred,
                include_inferred=request.include_inferred,
                excluded=excluded,
            )
            steps.append("two_hop_expanded")

        retrieved = self._retrieve_evidence(
            request,
            [item for _, item in anchors],
            policy=policy,
            excluded=excluded,
        )
        steps.append("retrieved")

        memory_items, memory_status = self._load_memory(request.project_id)
        steps.append("memory_loaded")

        anchors_items = [item for _, item in anchors]
        anchors_items, verified, inferred, retrieved, memory_items = (
            self._exclude_non_current(
                anchors_items,
                verified,
                inferred,
                retrieved,
                memory_items,
                excluded,
                evidence_signals=evidence_signals,
            )
        )
        steps.append("freshness_filtered")

        anchors_items, verified, inferred, retrieved, memory_items = self._dedupe(
            anchors_items,
            verified,
            inferred,
            retrieved,
            memory_items,
            policy=policy,
        )
        steps.append("deduplicated")

        anchors_items, verified, inferred, retrieved, memory_items = (
            self._apply_policy_selection(
                request,
                policy,
                anchors_items,
                verified,
                inferred,
                retrieved,
                memory_items,
            )
        )
        steps.append("policy_selected")

        # Status and conflicts use pre-budget authorized evidence so truncation
        # cannot silently drop a conflict or empty a context (#675 / ADR 0011 §10.4).
        pre_budget_items = (*anchors_items, *verified, *inferred, *retrieved)
        pre_budget_signals = signals_from_included_items(pre_budget_items)

        # Scan project-associated descriptors so unsupported/malformed specs
        # and classification-derived contexts contribute even when unreachable
        # via anchors or relationship endpoints (#675 AC10 / ADR 0011 §10.5).
        project_associations = self._associations_for_project(request.project_id)
        workspace_descriptors = self._index.list_for_scope()
        scan_signals, scan_diagnostics, classified_scopes = (
            collect_project_descriptor_signals(
                descriptors=workspace_descriptors,
                catalog=self._catalog,
                project_associations=project_associations,
                scope_resolvers=self._scope_resolvers,
            )
        )
        for scope, diagnostic in scan_diagnostics.items():
            diagnostics_by_scope.setdefault(scope, diagnostic)

        (
            anchors_items,
            verified,
            inferred,
            retrieved,
            memory_items,
            used,
            truncated,
        ) = self._apply_budget(
            request,
            anchors_items,
            verified,
            inferred,
            retrieved,
            memory_items,
        )
        steps.append("budget_applied")

        context_groups = self._build_context_groups(
            anchors_items, verified, inferred, retrieved, memory_items
        )

        sync_rows = self._load_sync_statuses(
            request.project_id, project_associations
        )
        vocabulary_contexts = (
            () if self._vocabulary is None else self._vocabulary.contexts
        )
        context_status = build_context_status(
            policy=policy,
            vocabulary_contexts=vocabulary_contexts,
            associations=project_associations,
            sync_statuses=sync_rows,
            signals=merge_signals(
                evidence_signals, pre_budget_signals, scan_signals
            ),
            diagnostics_by_scope=diagnostics_by_scope,
            classified_scopes=classified_scopes,
        )
        steps.append("context_status_built")

        # Authorized conflict scope is built *after* freshness, purpose, and
        # inferred gating, from the pre-budget authorized set — not budget-
        # truncated bundle items (ADR 0011 §10.4 / ARCHITECTURE.md).
        conflict_scope = ConflictScopeBuilder()
        for item in pre_budget_items:
            descriptor = self._index.get(
                SourceReference(item.source_id, item.source_type)
            )
            if descriptor is not None:
                conflict_scope.add_descriptor(descriptor)
        for view in relationship_views:
            conflict_scope.add_relationship_view(view)
        authorized = conflict_scope.build(
            context_status=context_status,
            policy=policy,
        )
        conflicts = detect_structural_conflicts(authorized)
        if self._memory is not None:
            conflicts = label_conflict_resolutions(
                conflicts,
                self._memory.list_approved(request.project_id),
            )
        steps.append("conflicts_detected")

        component_dependencies, used, truncated = self._apply_component_dependencies(
            request,
            policy=policy,
            used=used,
            truncated=truncated,
            descriptors=workspace_descriptors,
            project_associations=project_associations,
        )
        steps.append("component_dependencies_built")

        counts = {
            "anchors": len(anchors_items),
            "verified_related": len(verified),
            "inferred_related": len(inferred),
            "retrieved_evidence": len(retrieved),
            "approved_memory": len(memory_items),
            "excluded": excluded.freeze().total(),
            "unresolved_anchors": len(unresolved),
            "component_dependencies": len(component_dependencies),
        }
        return ProjectContextBundle(
            project_id=request.project_id,
            purpose=request.purpose,
            anchors=tuple(anchors_items),
            verified_related=tuple(verified),
            inferred_related=tuple(inferred),
            retrieved_evidence=tuple(retrieved),
            approved_memory=tuple(memory_items),
            excluded=excluded.freeze(),
            trace=ContextBundleTrace(
                steps=tuple(steps),
                counts=counts,
                budget_limit=request.token_budget,
                budget_used=used,
                truncated_sections=tuple(truncated),
                unresolved_anchors=tuple(unresolved),
                memory_status=memory_status,
                history_status=history_status,
            ),
            context_groups=context_groups,
            context_status=context_status,
            conflicts=conflicts,
            component_dependencies=component_dependencies,
        )

    def _resolve_policy(self, purpose: str) -> ContextSelectionPolicy | None:
        if purpose == BUILT_IN_PURPOSE_ANSWER:
            return None
        return self._policies.get(purpose)

    def _validate_request(self, request: AssembleProjectContextRequest) -> None:
        if request.purpose == BUILT_IN_PURPOSE_ANSWER:
            if request.contexts:
                raise ApplicationValidationError(
                    "contexts narrowing is not supported for the built-in 'answer' purpose"
                )
        elif not self._policies.has(request.purpose):
            raise ApplicationValidationError("purpose is not supported")
        else:
            policy = self._policies.get(request.purpose)
            assert policy is not None
            allowed = set(policy.included_contexts())
            if any(ctx not in allowed for ctx in request.contexts):
                raise ApplicationValidationError(
                    "contexts contains tokens outside the purpose's contexts"
                )
        has_anchor = any(
            isinstance(anchor, str) and anchor.strip() for anchor in request.anchors
        )
        if not has_anchor and not request.query.strip():
            raise ApplicationValidationError(
                "anchors or query must be provided"
            )
        if request.token_budget < 1:
            raise ApplicationValidationError(
                "token_budget must be a positive integer"
            )
        self._validate_section_weights(request.section_weights)
        query = request.query.strip()
        if query:
            if len(query) > self._max_input_length:
                raise InputRejectedError(
                    f"query must be at most {self._max_input_length} characters, "
                    f"got {len(query)}"
                )
            reject_unsafe_query(query)

    def _validate_section_weights(
        self, weights: Mapping[str, float] | None
    ) -> None:
        if weights is None:
            return
        for name, value in weights.items():
            if name not in _KNOWN_SECTION_WEIGHTS:
                raise ApplicationValidationError(
                    "section_weights contains an unknown section name"
                )
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ApplicationValidationError(
                    "section_weights values must be non-negative finite numbers"
                )
            if not math.isfinite(float(value)) or float(value) < 0:
                raise ApplicationValidationError(
                    "section_weights values must be non-negative finite numbers"
                )

    def _resolve_anchors(
        self,
        request: AssembleProjectContextRequest,
        *,
        evidence_signals: dict[str, ContextEvidenceSignal] | None = None,
        diagnostics_by_scope: dict[tuple[str, str, str], str | None] | None = None,
    ) -> tuple[list[tuple[str, ContextBundleItem]], tuple[str, ...]]:
        if not request.anchors:
            return [], ()
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in request.anchors:
            if not isinstance(raw, str):
                continue
            key = raw.strip()
            if not key or key in seen:
                continue
            seen.add(key)
            normalized.append(key)
        if not normalized:
            return [], ()
        resolved: list[tuple[str, ContextBundleItem]] = []
        unresolved: list[str] = []
        for key in normalized:
            matches = self._lookup.execute((key,), project_id=request.project_id)
            found = False
            for match in matches:
                associations = self._associations_for(
                    match.descriptor.reference, request.project_id
                )
                if match.descriptor.diagnostic == "unsupported":
                    self._note_descriptor_unsupported(
                        match.descriptor,
                        associations,
                        evidence_signals,
                        diagnostics_by_scope,
                    )
                    continue
                item = self._item_from_descriptor(
                    match.descriptor, request.project_id
                )
                if item is None:
                    continue
                found = True
                resolved.append((key, item))
            if not found:
                unresolved.append(key)
        return resolved, tuple(unresolved)

    def _collect_one_hop(
        self,
        project_id: str,
        anchors: Sequence[tuple[str, ContextBundleItem]],
        *,
        policy: ContextSelectionPolicy | None,
        include_inferred: bool,
        excluded: _ExclusionTally,
        evidence_signals: dict[str, ContextEvidenceSignal],
        diagnostics_by_scope: dict[tuple[str, str, str], str | None],
        relationship_views: list[RelationshipView] | None = None,
    ) -> tuple[list[ContextBundleItem], list[ContextBundleItem]]:
        # List once per distinct key, then keep one view per relationship_id so
        # multi-match anchors and shared edges are not counted twice.
        views_by_id: dict[str, RelationshipView] = {}
        listed_keys: set[str] = set()
        for anchor_key, _item in anchors:
            if anchor_key in listed_keys:
                continue
            listed_keys.add(anchor_key)
            for view in self._list_relationships.execute(
                project_id, anchor_key, filters=None
            ):
                views_by_id.setdefault(view.relationship_id, view)
        ranked = sorted(
            views_by_id.values(),
            key=lambda view: (
                -view.confidence,
                view.canonical_relation_type or view.relation_type,
                view.object.source_type or "",
                view.object.source_id or "",
                view.object.part_key or "",
            ),
        )
        if relationship_views is not None:
            relationship_views.extend(ranked)
        verified: list[ContextBundleItem] = []
        inferred: list[ContextBundleItem] = []
        for view in ranked:
            if view.verification == VERIFICATION_REJECTED:
                continue
            if view.freshness == FRESHNESS_STALE:
                excluded.add_for_relationship(
                    view.relationship_id, EXCLUDED_STALE
                )
                self._note_endpoint_signal(
                    project_id,
                    view,
                    evidence_signals,
                    diagnostics_by_scope,
                    stale=True,
                )
                continue
            if view.freshness == FRESHNESS_REMOVED:
                excluded.add_for_relationship(
                    view.relationship_id, EXCLUDED_REMOVED
                )
                continue
            if view.freshness != FRESHNESS_CURRENT:
                excluded.add_for_relationship(
                    view.relationship_id, EXCLUDED_NON_CURRENT
                )
                continue
            neighbour = self._neighbour_item(
                project_id,
                view,
                policy=policy,
                excluded=excluded,
                section_inferred=view.verification == VERIFICATION_UNVERIFIED,
                evidence_signals=evidence_signals,
                diagnostics_by_scope=diagnostics_by_scope,
            )
            if neighbour is None:
                continue
            if view.verification == VERIFICATION_VERIFIED:
                verified.append(neighbour)
            elif view.verification == VERIFICATION_UNVERIFIED and include_inferred:
                inferred.append(
                    replace(
                        neighbour,
                        untrusted=True,
                        label="inferred",
                        assertion="candidate",
                    )
                )
        return verified, inferred

    def _neighbour_item(
        self,
        project_id: str,
        view: RelationshipView,
        *,
        excluded: _ExclusionTally,
        policy: ContextSelectionPolicy | None = None,
        section_inferred: bool = False,
        evidence_signals: dict[str, ContextEvidenceSignal] | None = None,
        diagnostics_by_scope: dict[tuple[str, str, str], str | None] | None = None,
    ) -> ContextBundleItem | None:
        endpoint = view.object if view.direction == "outward" else view.subject
        if endpoint.kind == "unresolved":
            excluded.add_for_relationship(
                view.relationship_id, EXCLUDED_UNRESOLVED
            )
            return None
        if endpoint.source_type is None or endpoint.source_id is None:
            excluded.add_for_relationship(
                view.relationship_id, EXCLUDED_UNRESOLVED
            )
            return None
        reference = SourceReference(endpoint.source_id, endpoint.source_type)
        descriptor = self._index.get(reference)
        if descriptor is None:
            excluded.add_for_relationship(
                view.relationship_id, EXCLUDED_UNRESOLVED
            )
            return None
        associations = self._associations_for(reference, project_id)
        if not associations:
            excluded.add_for_relationship(
                view.relationship_id, EXCLUDED_CROSS_PROJECT
            )
            return None
        if descriptor.diagnostic == "unsupported":
            self._note_descriptor_unsupported(
                descriptor,
                associations,
                evidence_signals,
                diagnostics_by_scope,
            )
            return None
        # Keep listing-perspective relation_type on the item; classify with
        # the canonical name so inward inverses still match pack rules.
        canonical = view.canonical_relation_type or view.relation_type
        item = self._item_from_descriptor(
            descriptor,
            project_id,
            relation_type=view.relation_type,
            direction=view.direction,
            confidence=view.confidence,
            relation_origin=view.origin,
            relation_verification=view.verification,
        )
        if item is None:
            return None
        assertion_item = replace(
            item,
            relation_type=canonical,
            relation_types=(canonical,) if canonical else (),
        )
        assertion = self._classify_assertion(
            assertion_item,
            policy=policy,
            section_inferred=section_inferred,
            allow_retrieved_only=False,
        )
        return replace(item, assertion=assertion)

    def _retrieve_evidence(
        self,
        request: AssembleProjectContextRequest,
        anchor_items: Sequence[ContextBundleItem],
        *,
        policy: ContextSelectionPolicy | None,
        excluded: _ExclusionTally,
    ) -> list[ContextBundleItem]:
        parts: list[str] = []
        if request.query.strip():
            parts.append(request.query.strip())
        for item in anchor_items:
            title = self._title_for(item)
            if title:
                parts.append(title[: self._max_input_length])
        if not parts:
            return []
        query = " ".join(parts)
        if len(query) > self._max_input_length:
            query = query[: self._max_input_length]
        # Over-fetch so first-chunk self-hits already in anchors can be kept
        # without counting toward the non-anchor limit of 8.
        fetch_limit = _DEFAULT_RETRIEVAL_LIMIT + len(
            {(item.source_type, item.source_id) for item in anchor_items}
        )
        # Filter contexts before the retrieval limit so purpose/request
        # narrowing cannot drop matching hits that rank below excluded ones.
        retrieval_contexts: tuple[str, ...] = ()
        if policy is not None:
            retrieval_contexts = request.contexts or policy.included_contexts()
        response = self._retrieve.execute(
            RetrieveRequest(
                query=query,
                retrieval_limit=fetch_limit,
                project_id=request.project_id,
                contexts=retrieval_contexts,
            )
        )
        anchor_chunks = {
            (item.source_type, item.source_id, item.chunk_index)
            for item in anchor_items
        }
        items: list[ContextBundleItem] = []
        others = 0
        for hit in response.hits:
            reference = hit.chunk.reference
            is_anchor = (
                reference.source_type,
                reference.source_id,
                hit.chunk.index,
            ) in anchor_chunks
            associations = self._associations_for(reference, request.project_id)
            if not associations:
                excluded.add(EXCLUDED_CROSS_PROJECT)
                continue
            items.append(
                ContextBundleItem(
                    source_type=reference.source_type,
                    source_id=reference.source_id,
                    revision=self._revision_for(reference),
                    association=scope_token(associations[0].scope),
                    text=hit.chunk.content,
                    untrusted=True,
                    chunk_index=hit.chunk.index,
                )
            )
            if not is_anchor:
                others += 1
            if others >= _DEFAULT_RETRIEVAL_LIMIT:
                break
        return items

    def _title_for(self, item: ContextBundleItem) -> str:
        descriptor = self._index.get(
            SourceReference(item.source_id, item.source_type)
        )
        if descriptor is not None and descriptor.title and descriptor.title.strip():
            return descriptor.title.strip()
        return item.source_id

    def _load_memory(
        self, project_id: str
    ) -> tuple[list[ContextBundleItem], str]:
        if self._memory is None:
            return [], MEMORY_ABSENT
        approved = self._memory.list_approved(project_id)
        items = [
            ContextBundleItem(
                source_type=item.source_type or "project_memory",
                source_id=item.source_id or item.item_id,
                revision=item.revision or "",
                association=item.association or "",
                text=item.text,
                untrusted=True,
                review_state=item.review_state or "current",
                item_id=item.item_id,
            )
            for item in approved
        ]
        status = MEMORY_EMPTY if not items else "available"
        items.sort(key=lambda item: item.item_id or item.source_id)
        return items, status

    def _exclude_non_current(
        self,
        anchors: list[ContextBundleItem],
        verified: list[ContextBundleItem],
        inferred: list[ContextBundleItem],
        retrieved: list[ContextBundleItem],
        memory: list[ContextBundleItem],
        excluded: _ExclusionTally,
        *,
        evidence_signals: dict[str, ContextEvidenceSignal] | None = None,
    ) -> tuple[
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
    ]:
        counted: set[tuple[object, ...]] = set()

        def keep(items: list[ContextBundleItem]) -> list[ContextBundleItem]:
            kept: list[ContextBundleItem] = []
            for item in items:
                reference = SourceReference(item.source_id, item.source_type)
                if not self._is_current(reference, item.revision):
                    if evidence_signals is not None:
                        self._mark_signal(
                            evidence_signals,
                            self._contexts_for_item(item),
                            stale=True,
                        )
                    key = (item.source_type, item.source_id, item.chunk_index)
                    if key not in counted:
                        counted.add(key)
                        excluded.add(EXCLUDED_NON_CURRENT)
                    continue
                kept.append(item)
            return kept

        return (
            keep(anchors),
            keep(verified),
            keep(inferred),
            keep(retrieved),
            memory,
        )

    def _dedupe(
        self,
        anchors: list[ContextBundleItem],
        verified: list[ContextBundleItem],
        inferred: list[ContextBundleItem],
        retrieved: list[ContextBundleItem],
        memory: list[ContextBundleItem],
        *,
        policy: ContextSelectionPolicy | None = None,
    ) -> tuple[
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
    ]:
        # Same key in every section: source + chunk (+ memory item_id).
        # Verified relation types merge onto the kept earlier item. Inferred
        # must not absorb onto earlier sections. Retrieved is deduplicated
        # only against itself; `_apply_budget` drops copies that survive in
        # another section after that section's budget is applied.
        location: dict[tuple[object, ...], tuple[list[ContextBundleItem], int]] = {}

        def item_key(item: ContextBundleItem) -> tuple[object, ...]:
            return (
                item.source_type,
                item.source_id,
                item.chunk_index,
                item.item_id,
            )

        def merge_relations(
            existing: ContextBundleItem, incoming: ContextBundleItem
        ) -> ContextBundleItem:
            types: list[str] = []
            for value in (
                *existing.relation_types,
                existing.relation_type,
                *incoming.relation_types,
                incoming.relation_type,
            ):
                if value and value not in types:
                    types.append(value)
            # Labels are decided per edge before dedupe; keep the stronger one.
            return replace(
                existing,
                relation_type=types[0] if types else existing.relation_type,
                relation_types=tuple(types),
                direction=existing.direction or incoming.direction,
                relation_origin=existing.relation_origin or incoming.relation_origin,
                relation_verification=(
                    existing.relation_verification or incoming.relation_verification
                ),
                context_evidence=existing.context_evidence or incoming.context_evidence,
                assertion=self._prefer_assertion(
                    existing.assertion, incoming.assertion, policy=policy
                ),
            )

        def seed_types(item: ContextBundleItem) -> ContextBundleItem:
            if item.relation_type and not item.relation_types:
                return replace(item, relation_types=(item.relation_type,))
            return item

        def filter_section(
            items: list[ContextBundleItem],
            *,
            absorb_relations: bool = False,
        ) -> list[ContextBundleItem]:
            kept: list[ContextBundleItem] = []
            local: dict[tuple[object, ...], int] = {}
            for item in items:
                key = item_key(item)
                item = seed_types(item)
                if key in local:
                    idx = local[key]
                    kept[idx] = merge_relations(kept[idx], item)
                    location[key] = (kept, idx)
                    continue
                if key in location:
                    if absorb_relations:
                        section, idx = location[key]
                        section[idx] = merge_relations(section[idx], item)
                    continue
                local[key] = len(kept)
                kept.append(item)
                location[key] = (kept, local[key])
            return kept

        anchors = filter_section(anchors)
        verified = filter_section(verified, absorb_relations=True)
        inferred = filter_section(inferred)
        memory = filter_section(memory)
        location.clear()
        retrieved = filter_section(retrieved)
        return anchors, verified, inferred, retrieved, memory

    def _apply_budget(
        self,
        request: AssembleProjectContextRequest,
        anchors: list[ContextBundleItem],
        verified: list[ContextBundleItem],
        inferred: list[ContextBundleItem],
        retrieved: list[ContextBundleItem],
        memory: list[ContextBundleItem],
    ) -> tuple[
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
        int,
        list[str],
    ]:
        weights = dict(request.section_weights or DEFAULT_SECTION_WEIGHTS)
        active: list[str] = [SECTION_ANCHORS, SECTION_VERIFIED_RELATED]
        if retrieved:
            active.append(SECTION_RETRIEVED_EVIDENCE)
        elif SECTION_RETRIEVED_EVIDENCE in weights:
            active.append(SECTION_RETRIEVED_EVIDENCE)
        if self._memory is not None:
            active.append(SECTION_APPROVED_MEMORY)
        if request.include_inferred:
            active.append(SECTION_INFERRED_RELATED)
        # Always allocate retrieved slot even when empty so weights stay stable.
        if SECTION_RETRIEVED_EVIDENCE not in active:
            active.append(SECTION_RETRIEVED_EVIDENCE)
        active_weights = {key: weights.get(key, 0.0) for key in active}
        total = sum(active_weights.values()) or 1.0
        budgets = {
            key: int(request.token_budget * (value / total))
            for key, value in active_weights.items()
        }
        # Give remainder to retrieved_evidence.
        allocated = sum(budgets.values())
        if allocated < request.token_budget:
            budgets[SECTION_RETRIEVED_EVIDENCE] = (
                budgets.get(SECTION_RETRIEVED_EVIDENCE, 0)
                + (request.token_budget - allocated)
            )

        truncated: list[str] = []
        used = 0

        def take(
            section: str, items: list[ContextBundleItem]
        ) -> list[ContextBundleItem]:
            nonlocal used
            limit = budgets.get(section, 0)
            kept: list[ContextBundleItem] = []
            section_used = 0
            for item in items:
                cost = self._token_counter.count(item.text)
                if section_used + cost > limit:
                    truncated.append(section)
                    break
                kept.append(item)
                section_used += cost
            used += section_used
            return kept

        anchors = take(SECTION_ANCHORS, anchors)
        verified = take(SECTION_VERIFIED_RELATED, verified)
        memory = take(SECTION_APPROVED_MEMORY, memory)
        # Budget inferred before retrieved so labelled rows keep their share;
        # then drop retrieved copies of chunks that survived in labelled
        # sections so overflow still fills retrieved_evidence.
        inferred = take(SECTION_INFERRED_RELATED, inferred)
        labelled_keys = {
            (
                item.source_type,
                item.source_id,
                item.chunk_index,
                item.item_id,
            )
            for item in (*anchors, *verified, *inferred)
        }
        retrieved = [
            item
            for item in retrieved
            if (
                item.source_type,
                item.source_id,
                item.chunk_index,
                item.item_id,
            )
            not in labelled_keys
        ]
        retrieved = take(SECTION_RETRIEVED_EVIDENCE, retrieved)
        # Stable unique truncated labels.
        truncated = list(dict.fromkeys(truncated))
        return anchors, verified, inferred, retrieved, memory, used, truncated

    def _item_from_descriptor(
        self,
        descriptor: ArtifactDescriptor,
        project_id: str,
        *,
        relation_type: str | None = None,
        direction: str | None = None,
        confidence: float | None = None,
        relation_origin: str | None = None,
        relation_verification: str | None = None,
    ) -> ContextBundleItem | None:
        del confidence
        association = self._association_token(descriptor.reference, project_id)
        text = self._text_for(descriptor)
        types = (relation_type,) if relation_type else ()
        return ContextBundleItem(
            source_type=descriptor.reference.source_type,
            source_id=descriptor.reference.source_id,
            revision=descriptor.revision,
            association=association,
            text=text,
            untrusted=True,
            relation_type=relation_type,
            relation_types=types,
            direction=direction,
            chunk_index=0,
            relation_origin=relation_origin,
            relation_verification=relation_verification,
        )

    def _apply_policy_selection(
        self,
        request: AssembleProjectContextRequest,
        policy: ContextSelectionPolicy | None,
        anchors: list[ContextBundleItem],
        verified: list[ContextBundleItem],
        inferred: list[ContextBundleItem],
        retrieved: list[ContextBundleItem],
        memory: list[ContextBundleItem],
    ) -> tuple[
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
        list[ContextBundleItem],
    ]:
        narrow = tuple(ctx for ctx in request.contexts if ctx)
        # Source-level labels so later retrieved chunks inherit relation truth
        # (including anchors that absorbed a linked-neighbour assertion).
        source_assertions: dict[tuple[str, str], str | None] = {}
        for item in (*anchors, *verified, *inferred):
            key = (item.source_type, item.source_id)
            source_assertions[key] = self._prefer_assertion(
                source_assertions.get(key), item.assertion, policy=policy
            )

        def decorate(
            items: list[ContextBundleItem],
            *,
            section: str,
        ) -> list[ContextBundleItem]:
            kept: list[ContextBundleItem] = []
            for item in items:
                if section == SECTION_APPROVED_MEMORY:
                    # ADR 0011 §10: approved memory is its own section, not a
                    # context; context filtering must not drop it.
                    kept.append(replace(item, assertion=None, context_evidence=()))
                    continue
                memberships = self._memberships_for(item, policy, narrow)
                if policy is not None and not memberships:
                    continue
                if section == SECTION_ANCHORS:
                    # Keep a label merged from a link to another anchor.
                    assertion: str | None = item.assertion
                elif section == SECTION_INFERRED_RELATED:
                    assertion = "candidate"
                elif section == SECTION_RETRIEVED_EVIDENCE:
                    src = (item.source_type, item.source_id)
                    if src in source_assertions:
                        inherited = source_assertions[src]
                        assertion = (
                            inherited if inherited is not None else item.assertion
                        )
                    elif item.relation_type or item.relation_types:
                        assertion = item.assertion
                    else:
                        assertion = "retrieved_only"
                else:
                    assertion = item.assertion
                kept.append(
                    replace(
                        item,
                        context_evidence=tuple(memberships),
                        assertion=assertion,
                    )
                )
            return self._rank_by_context_weight(kept, policy)

        return (
            decorate(anchors, section=SECTION_ANCHORS),
            decorate(verified, section=SECTION_VERIFIED_RELATED),
            decorate(inferred, section=SECTION_INFERRED_RELATED),
            decorate(retrieved, section=SECTION_RETRIEVED_EVIDENCE),
            decorate(memory, section=SECTION_APPROVED_MEMORY),
        )

    def _memberships_for(
        self,
        item: ContextBundleItem,
        policy: ContextSelectionPolicy | None,
        narrow: tuple[str, ...],
    ) -> list[ContextEvidenceMembership]:
        descriptor = self._index.get(
            SourceReference(item.source_id, item.source_type)
        )
        assignments = () if descriptor is None else descriptor.contexts
        memberships: list[ContextEvidenceMembership] = []
        for assignment in assignments:
            context = assignment.context
            if narrow and context not in narrow:
                continue
            if policy is None:
                memberships.append(
                    ContextEvidenceMembership(
                        context=context,
                        reason=assignment.reason,
                        evidence_roles=(),
                    )
                )
                continue
            roles = policy.roles_for(context)
            if roles is None or not roles:
                continue
            memberships.append(
                ContextEvidenceMembership(
                    context=context,
                    reason=assignment.reason,
                    evidence_roles=roles,
                )
            )
        return memberships

    def _prefer_assertion(
        self,
        left: str | None,
        right: str | None,
        *,
        policy: ContextSelectionPolicy | None = None,
    ) -> str | None:
        if left is None:
            return right
        if right is None:
            return left

        def rank(label: str) -> tuple[int, int]:
            # Pack rule labels first (ADR 0011 §3), ordered by assertion_rules.
            if policy is not None:
                for index, rule in enumerate(policy.assertion_rules):
                    if rule.label == label:
                        return (0, index)
            if label in _CORE_ASSERTION_RANK:
                return (1, _CORE_ASSERTION_RANK[label])
            return (2, 0)

        return left if rank(left) <= rank(right) else right

    def _classify_assertion(
        self,
        item: ContextBundleItem,
        *,
        policy: ContextSelectionPolicy | None,
        section_inferred: bool,
        allow_retrieved_only: bool = True,
    ) -> str | None:
        if section_inferred or item.label == "inferred":
            return "candidate"
        relation_types = tuple(
            dict.fromkeys(
                [
                    *item.relation_types,
                    *([item.relation_type] if item.relation_type else []),
                ]
            )
        )
        if policy is not None:
            for rule in policy.assertion_rules:
                if rule.relation_type not in relation_types:
                    continue
                if rule.origins is not None and (
                    item.relation_origin is None
                    or item.relation_origin not in rule.origins
                ):
                    continue
                if rule.verifications is not None and (
                    item.relation_verification is None
                    or item.relation_verification not in rule.verifications
                ):
                    continue
                return rule.label
        if not relation_types:
            return "retrieved_only" if allow_retrieved_only else None
        return "related"

    def _rank_by_context_weight(
        self,
        items: list[ContextBundleItem],
        policy: ContextSelectionPolicy | None,
    ) -> list[ContextBundleItem]:
        def weight_for(item: ContextBundleItem) -> float:
            if policy is None or not item.context_evidence:
                return 0.0
            weights: list[float] = []
            for membership in item.context_evidence:
                budget = policy.contexts.get(membership.context)
                if budget is not None:
                    weights.append(budget.weight)
            return max(weights) if weights else 0.0

        # Stable sort by weight only so equal weights keep retrieval /
        # confidence / caller order (ADR 0011 §10.3 decision 7 for answer).
        return sorted(items, key=lambda item: -weight_for(item))

    def _build_context_groups(
        self,
        *sections: list[ContextBundleItem],
    ) -> Mapping[str, tuple[ContextGroupEntry, ...]]:
        groups: dict[str, list[ContextGroupEntry]] = {}
        seen: dict[str, set[tuple[object, ...]]] = {}
        for section in sections:
            for item in section:
                key = item_identity_key(item)
                for membership in item.context_evidence:
                    bucket = groups.setdefault(membership.context, [])
                    seen_keys = seen.setdefault(membership.context, set())
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    bucket.append(
                        ContextGroupEntry(
                            item_key=key,
                            evidence_roles=membership.evidence_roles,
                        )
                    )
        return {
            context: tuple(entries)
            for context, entries in sorted(groups.items())
        }

    def _collect_declared_two_hop(
        self,
        project_id: str,
        anchors: Sequence[tuple[str, ContextBundleItem]],
        *,
        policy: ContextSelectionPolicy,
        verified: list[ContextBundleItem],
        inferred: list[ContextBundleItem],
        include_inferred: bool,
        excluded: _ExclusionTally,
    ) -> tuple[list[ContextBundleItem], list[ContextBundleItem]]:
        verified_out = list(verified)
        inferred_out = list(inferred)
        # Keep verified and inferred keys separate so an inferred hit cannot
        # block a later verified path (_dedupe drops the inferred copy).
        seen_verified = {item_identity_key(item) for item in verified_out}
        seen_inferred = {item_identity_key(item) for item in inferred_out}
        for path in policy.two_hop_paths:
            hop1, hop2 = path.steps
            for anchor_key, anchor_item in anchors:
                if path.anchor_contexts:
                    descriptor = self._index.get(
                        SourceReference(
                            anchor_item.source_id, anchor_item.source_type
                        )
                    )
                    anchor_contexts = {
                        assignment.context
                        for assignment in (
                            () if descriptor is None else descriptor.contexts
                        )
                    }
                    if not (anchor_contexts & path.anchor_contexts):
                        continue
                midpoints = self._list_relationships.execute(
                    project_id, anchor_key, filters=None
                )
                for mid_view in sorted(
                    midpoints,
                    key=lambda view: (
                        -view.confidence,
                        view.canonical_relation_type or view.relation_type,
                        view.object.source_id or "",
                    ),
                ):
                    if not self._view_matches_step(mid_view, hop1):
                        continue
                    if mid_view.verification == VERIFICATION_REJECTED:
                        continue
                    mid_endpoint = (
                        mid_view.object
                        if mid_view.direction == "outward"
                        else mid_view.subject
                    )
                    if hop1.endpoint_contexts and not (
                        set(mid_endpoint.contexts) & hop1.endpoint_contexts
                    ):
                        continue
                    if mid_view.freshness != FRESHNESS_CURRENT:
                        continue
                    first_hop_unverified = (
                        mid_view.verification == VERIFICATION_UNVERIFIED
                    )
                    if first_hop_unverified and not include_inferred:
                        continue
                    list_key = self._list_key_for_endpoint(mid_endpoint)
                    if list_key is None:
                        continue
                    try:
                        second = self._list_relationships.execute(
                            project_id, list_key, filters=None
                        )
                    except ArtifactNotVisibleError:
                        continue
                    for end_view in sorted(
                        second,
                        key=lambda view: (
                            -view.confidence,
                            view.canonical_relation_type or view.relation_type,
                            view.object.source_id or "",
                        ),
                    ):
                        if not self._edge_on_midpoint_source(
                            end_view, mid_endpoint
                        ):
                            continue
                        if not self._view_matches_step(end_view, hop2):
                            continue
                        end_endpoint = (
                            end_view.object
                            if end_view.direction == "outward"
                            else end_view.subject
                        )
                        if hop2.endpoint_contexts and not (
                            set(end_endpoint.contexts) & hop2.endpoint_contexts
                        ):
                            continue
                        if end_view.freshness == FRESHNESS_STALE:
                            excluded.add_for_relationship(
                                end_view.relationship_id, EXCLUDED_STALE
                            )
                            continue
                        if end_view.freshness == FRESHNESS_REMOVED:
                            excluded.add_for_relationship(
                                end_view.relationship_id, EXCLUDED_REMOVED
                            )
                            continue
                        if end_view.freshness != FRESHNESS_CURRENT:
                            excluded.add_for_relationship(
                                end_view.relationship_id, EXCLUDED_NON_CURRENT
                            )
                            continue
                        if end_view.verification == VERIFICATION_REJECTED:
                            continue
                        emit_inferred = first_hop_unverified or (
                            end_view.verification == VERIFICATION_UNVERIFIED
                        )
                        if emit_inferred and not include_inferred:
                            continue
                        if (
                            not emit_inferred
                            and end_view.verification != VERIFICATION_VERIFIED
                        ):
                            continue
                        neighbour = self._neighbour_item(
                            project_id,
                            end_view,
                            policy=policy,
                            excluded=excluded,
                            section_inferred=emit_inferred,
                        )
                        if neighbour is None:
                            continue
                        key = item_identity_key(neighbour)
                        # Never treat the original anchor as a two-hop hit.
                        if any(
                            item_identity_key(item) == key
                            for _, item in anchors
                        ):
                            continue
                        if emit_inferred:
                            if key in seen_verified or key in seen_inferred:
                                continue
                            inferred_out.append(
                                replace(
                                    neighbour,
                                    label="inferred",
                                    untrusted=True,
                                    assertion="candidate",
                                )
                            )
                            seen_inferred.add(key)
                        else:
                            if key in seen_verified:
                                continue
                            verified_out.append(neighbour)
                            seen_verified.add(key)
        return verified_out, inferred_out

    def _list_key_for_endpoint(self, endpoint: object) -> str | None:
        """Resolve a list key: part_key, unresolved key, or index external key."""
        part_key = getattr(endpoint, "part_key", None)
        if part_key:
            return part_key
        key = getattr(endpoint, "key", None)
        if key:
            return key
        source_type = getattr(endpoint, "source_type", None)
        source_id = getattr(endpoint, "source_id", None)
        if source_type is None or source_id is None:
            return None
        descriptor = self._index.get(SourceReference(source_id, source_type))
        if descriptor is None or not descriptor.external_keys:
            return None
        return descriptor.external_keys[0]

    def _edge_on_midpoint_source(
        self, view: RelationshipView, midpoint: object
    ) -> bool:
        mid_type = getattr(midpoint, "source_type", None)
        mid_id = getattr(midpoint, "source_id", None)
        mid_part = getattr(midpoint, "part_key", None)
        if mid_type is None or mid_id is None:
            return False
        for endpoint in (view.subject, view.object):
            if endpoint.source_type != mid_type or endpoint.source_id != mid_id:
                continue
            if mid_part is None or endpoint.part_key == mid_part:
                return True
        return False

    def _view_matches_step(self, view: RelationshipView, step: object) -> bool:
        from domain.project.selection_policy import TwoHopPathStep

        assert isinstance(step, TwoHopPathStep)
        relation = view.canonical_relation_type or view.relation_type
        if relation != step.relation_type:
            return False
        return view.direction == step.direction

    def _load_sync_statuses(
        self,
        project_id: str,
        associations: Sequence[SourceAssociation],
    ):
        if self._sync_status is None:
            return ()
        try:
            return self._sync_status.statuses_for(project_id, associations)
        except Exception:
            # Fail closed to unknown without fabricating timestamps (#675 §7).
            from domain.project.context_outcomes import SyncOutcome
            from domain.project.ports import AssociationSyncStatus

            return tuple(
                AssociationSyncStatus(
                    scope=assoc.scope,
                    last_synced_at=None,
                    revision=None,
                    last_sync_outcome=SyncOutcome.UNKNOWN,
                )
                for assoc in associations
            )

    def _contexts_for_item(self, item: ContextBundleItem) -> tuple[str, ...]:
        if item.context_evidence:
            return tuple(membership.context for membership in item.context_evidence)
        descriptor = self._index.get(
            SourceReference(item.source_id, item.source_type)
        )
        if descriptor is None:
            return ()
        return tuple(assignment.context for assignment in descriptor.contexts)

    def _mark_signal(
        self,
        signals: dict[str, ContextEvidenceSignal],
        contexts: Sequence[str],
        *,
        current: bool = False,
        stale: bool = False,
        unsupported: bool = False,
    ) -> None:
        for context in contexts:
            existing = signals.get(context, ContextEvidenceSignal())
            signals[context] = ContextEvidenceSignal(
                has_current=existing.has_current or current,
                has_stale=existing.has_stale or stale,
                has_unsupported=existing.has_unsupported or unsupported,
            )

    def _note_descriptor_unsupported(
        self,
        descriptor: ArtifactDescriptor,
        associations: Sequence[SourceAssociation],
        evidence_signals: dict[str, ContextEvidenceSignal] | None,
        diagnostics_by_scope: dict[tuple[str, str, str], str | None] | None,
    ) -> None:
        contexts = tuple(assignment.context for assignment in descriptor.contexts)
        if evidence_signals is not None:
            self._mark_signal(evidence_signals, contexts, unsupported=True)
        if diagnostics_by_scope is not None:
            for assoc in associations:
                diagnostics_by_scope[scope_key(assoc.scope)] = "unsupported"

    def _note_endpoint_signal(
        self,
        project_id: str,
        view: RelationshipView,
        evidence_signals: dict[str, ContextEvidenceSignal],
        diagnostics_by_scope: dict[tuple[str, str, str], str | None],
        *,
        stale: bool = False,
    ) -> None:
        endpoint = view.object if view.direction == "outward" else view.subject
        if endpoint.source_type is None or endpoint.source_id is None:
            return
        reference = SourceReference(endpoint.source_id, endpoint.source_type)
        descriptor = self._index.get(reference)
        if descriptor is None:
            return
        associations = self._associations_for(reference, project_id)
        if not associations:
            return
        contexts = tuple(assignment.context for assignment in descriptor.contexts)
        if descriptor.diagnostic == "unsupported":
            self._note_descriptor_unsupported(
                descriptor,
                associations,
                evidence_signals,
                diagnostics_by_scope,
            )
            return
        if stale:
            self._mark_signal(evidence_signals, contexts, stale=True)
            for assoc in associations:
                diagnostics_by_scope.setdefault(scope_key(assoc.scope), "stale")

    def _text_for(self, descriptor: ArtifactDescriptor) -> str:
        page = self._chunk_reader.list_source_chunks(
            descriptor.reference, limit=1
        )
        if page.chunks:
            return page.chunks[0].content
        return descriptor.title or descriptor.reference.source_id

    def _association_token(
        self, reference: SourceReference, project_id: str
    ) -> str:
        associations = self._associations_for(reference, project_id)
        if not associations:
            return ""
        return scope_token(associations[0].scope)

    def _revision_for(self, reference: SourceReference) -> str:
        descriptor = self._index.get(reference)
        if descriptor is not None:
            return descriptor.revision
        document = self._catalog.get(reference)
        if document is not None:
            return document.revision or ""
        return ""

    def _is_current(self, reference: SourceReference, revision: str) -> bool:
        document = self._catalog.get(reference)
        if document is None:
            # Memory / synthetic items without catalog rows stay.
            return True
        if document.status is not CatalogStatus.READY:
            return False
        if revision and document.revision and revision != document.revision:
            return False
        descriptor = self._index.get(reference)
        if (
            descriptor is not None
            and document.revision
            and descriptor.revision != document.revision
        ):
            return False
        return True

    def _apply_component_dependencies(
        self,
        request: AssembleProjectContextRequest,
        *,
        policy: ContextSelectionPolicy | None,
        used: int,
        truncated: list[str],
        descriptors: Sequence[ArtifactDescriptor] | None = None,
        project_associations: Sequence[SourceAssociation] | None = None,
    ) -> tuple[tuple[ComponentDependency, ...], int, list[str]]:
        candidates = self._collect_component_dependencies(
            request,
            policy=policy,
            descriptors=descriptors,
            project_associations=project_associations,
        )
        if not candidates:
            return (), used, truncated
        remaining = request.token_budget - used
        kept: list[ComponentDependency] = []
        section_used = 0
        skipped = False
        for item in candidates:
            cost = self._token_counter.count(self._dependency_citation(item))
            if section_used + cost > remaining:
                skipped = True
                continue
            kept.append(item)
            section_used += cost
        if skipped:
            truncated = [*truncated, SECTION_COMPONENT_DEPENDENCIES]
        used += section_used
        truncated = list(dict.fromkeys(truncated))
        return tuple(kept), used, truncated

    def _collect_component_dependencies(
        self,
        request: AssembleProjectContextRequest,
        *,
        policy: ContextSelectionPolicy | None,
        descriptors: Sequence[ArtifactDescriptor] | None = None,
        project_associations: Sequence[SourceAssociation] | None = None,
    ) -> tuple[ComponentDependency, ...]:
        if (
            self._list_project_relationships is None
            or self._components_for_project is None
            or self._component_ids_for is None
        ):
            return ()
        project_id = request.project_id
        components = {
            component.component_id: component
            for component in self._components_for_project(project_id)
        }
        cache = _DependencyLookupCache(self, project_id)
        # Same getattr + AbstractContextManager discovery as the status scan.
        with ExitStack() as scan_stack:
            for resolver in self._scope_resolvers.values():
                enter = getattr(resolver, "scan_identity_cache", None)
                if callable(enter):
                    cm = enter()
                    if isinstance(cm, AbstractContextManager):
                        scan_stack.enter_context(cm)
            cache.preload(
                descriptors=descriptors,
                project_associations=project_associations,
                components=components,
            )
            narrow = frozenset(request.contexts)
            grouped: dict[tuple[str, str, str], set[str]] = {}
            for edge in self._list_project_relationships(project_id):
                if edge.project_id != project_id:
                    continue
                classified = self._dependency_class(
                    edge, request.include_inferred
                )
                if classified is None:
                    continue
                if edge.needs_reconfirmation:
                    continue
                if not self._dependency_endpoints_visible(
                    edge,
                    project_id,
                    cache,
                    policy=policy,
                    narrow=narrow,
                ):
                    continue
                if not self._dependency_evidence_visible(
                    edge, project_id, cache
                ):
                    continue
                from_ids = self._effective_component_ids(
                    edge.subject, components, cache
                )
                to_ids = self._effective_component_ids(
                    edge.object, components, cache
                )
                if not from_ids or not to_ids:
                    continue
                for from_id in from_ids:
                    for to_id in to_ids:
                        if from_id == to_id:
                            continue
                        grouped.setdefault(
                            (from_id, to_id, classified), set()
                        ).add(edge.relationship_id)
            items: list[ComponentDependency] = []
            for (from_id, to_id, verification), relationship_ids in (
                grouped.items()
            ):
                from_component = components[from_id]
                to_component = components[to_id]
                sorted_ids = tuple(sorted(relationship_ids))
                items.append(
                    ComponentDependency(
                        from_component_id=from_id,
                        to_component_id=to_id,
                        from_name=from_component.name,
                        to_name=to_component.name,
                        relationship_ids=sorted_ids[
                            :_DEPENDENCY_CITATION_ID_LIMIT
                        ],
                        verification=verification,
                        relationship_count=len(sorted_ids),
                    )
                )
            items.sort(
                key=lambda item: (
                    item.from_name,
                    item.to_name,
                    item.verification,
                )
            )
            return tuple(items)

    def _dependency_class(
        self, edge: Relationship, include_inferred: bool
    ) -> str | None:
        if edge.verification == VERIFICATION_REJECTED:
            return None
        if edge.freshness != FRESHNESS_CURRENT:
            return None
        if edge.needs_reconfirmation:
            return None
        if edge.verification == VERIFICATION_VERIFIED:
            return DEPENDENCY_VERIFIED
        if (
            edge.verification == VERIFICATION_UNVERIFIED
            and include_inferred
        ):
            return DEPENDENCY_INFERRED
        return None

    def _dependency_endpoints_visible(
        self,
        edge: Relationship,
        project_id: str,
        cache: _DependencyLookupCache,
        *,
        policy: ContextSelectionPolicy | None,
        narrow: frozenset[str],
    ) -> bool:
        for endpoint in (edge.subject, edge.object):
            if not isinstance(endpoint, ArtifactRef):
                return False
            descriptor = cache.descriptor(endpoint.reference)
            if descriptor is None:
                return False
            if descriptor.diagnostic == "unsupported":
                return False
            if not cache.associations_for(endpoint.reference, project_id):
                return False
            if not self._dependency_is_current(
                cache, endpoint.reference, descriptor.revision
            ):
                return False
            if not self._dependency_endpoint_allowed(
                descriptor, policy=policy, narrow=narrow
            ):
                return False
        return True

    def _dependency_is_current(
        self,
        cache: _DependencyLookupCache,
        reference: SourceReference,
        revision: str,
    ) -> bool:
        document = cache.catalog_document(reference)
        if document is None:
            return True
        if document.status is not CatalogStatus.READY:
            return False
        if revision and document.revision and revision != document.revision:
            return False
        descriptor = cache.descriptor(reference)
        if (
            descriptor is not None
            and document.revision
            and descriptor.revision != document.revision
        ):
            return False
        return True

    def _dependency_endpoint_allowed(
        self,
        descriptor: ArtifactDescriptor,
        *,
        policy: ContextSelectionPolicy | None,
        narrow: frozenset[str],
    ) -> bool:
        if policy is None and not narrow:
            return True
        for assignment in descriptor.contexts:
            context = assignment.context
            if narrow and context not in narrow:
                continue
            if policy is None:
                return True
            roles = policy.roles_for(context)
            if roles:
                return True
        return False

    def _dependency_evidence_visible(
        self,
        edge: Relationship,
        project_id: str,
        cache: _DependencyLookupCache,
    ) -> bool:
        if not any(
            cache.associations_for(item.source, project_id)
            for item in edge.evidence
        ):
            return False
        live = tuple(
            item
            for item in edge.evidence
            if not _is_invalidated_revision(item.revision)
            and cache.associations_for(item.source, project_id)
        )
        if (
            not live
            and edge.freshness == FRESHNESS_CURRENT
            and not edge.needs_reconfirmation
        ):
            return False
        return True

    def _effective_component_ids(
        self,
        endpoint: ArtifactRef | UnresolvedKey,
        components: Mapping[str, ProjectComponent],
        cache: _DependencyLookupCache,
    ) -> tuple[str, ...]:
        if not isinstance(endpoint, ArtifactRef):
            return ()
        descriptor = cache.descriptor(endpoint.reference)
        if descriptor is None or self._component_ids_for is None:
            return ()
        live = set(cache.component_ids(endpoint.reference))
        return tuple(
            component_id
            for component_id in descriptor.component_ids
            if component_id in components and component_id in live
        )

    def _dependency_citation(self, item: ComponentDependency) -> str:
        cited = ""
        for relationship_id in item.relationship_ids:
            if cited:
                cited = f"{cited},{relationship_id}"
            else:
                cited = relationship_id
        citation = (
            f"{item.from_name}->{item.to_name} {item.verification} {cited}"
        )
        total = item.relationship_count or len(item.relationship_ids)
        if total > len(item.relationship_ids):
            citation = f"{citation} +{total}"
        return citation
