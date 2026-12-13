"""AssembleProjectContext context_status integration (#675 slice 1–2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from application.artifact.lookup import LookupArtifacts
from application.contracts import RetrieveRequest, RetrieveResponse
from application.project.assemble_context import (
    AssembleProjectContext,
    AssembleProjectContextRequest,
)
from application.relationship.list import (
    RelationshipEndpointView,
    RelationshipEvidenceView,
    RelationshipView,
)
from domain.artifact.kinds import ArtifactKind
from domain.artifact.models import ArtifactDescriptor, ContextAssignment
from domain.auth.principal import Principal
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ChunkPage,
    DocumentChunk,
    SourceMetadata,
    SourceReference,
)
from domain.project.access import ProjectAccessCaller
from domain.project.conflicts import KIND_DUPLICATE_KEY
from domain.project.context_outcomes import ContextOutcome, SyncOutcome
from domain.project.models import AssociationState, SourceAssociation, SourceScope
from domain.project.ports import (
    ApprovedMemoryItem,
    AssociationSyncStatus,
    ConflictCitation,
)
from domain.project.selection_policy import (
    ContextRoleBudget,
    ContextSelectionPolicy,
    ContextSelectionPolicyRegistry,
)
from domain.relationship.models import (
    FRESHNESS_CURRENT,
    FRESHNESS_STALE,
    VERIFICATION_VERIFIED,
)
from infrastructure.project.token_counter import CharacterTokenCounter
from test.document_doubles import InMemoryDocumentCatalog


def _caller() -> ProjectAccessCaller:
    return ProjectAccessCaller(
        principal=Principal(user_id="usr_1", username="alice"),
        workspace_id="ws-a",
    )


def _ref(source_id: str, source_type: str = "jira") -> SourceReference:
    return SourceReference(source_id, source_type)


def _descriptor(
    source_id: str,
    key: str,
    *,
    contexts: tuple[str, ...] = ("business",),
    revision: str = "r1",
    diagnostic: str | None = None,
    source_type: str = "jira",
) -> ArtifactDescriptor:
    return ArtifactDescriptor(
        reference=_ref(source_id, source_type),
        revision=revision,
        kind=ArtifactKind.STORY,
        contexts=tuple(
            ContextAssignment(context, "role_default") for context in contexts
        ),
        external_keys=(key,),
        title=key,
        diagnostic=diagnostic,
    )


@dataclass
class _Index:
    descriptors: dict[SourceReference, ArtifactDescriptor] = field(
        default_factory=dict
    )

    def upsert(self, descriptor: ArtifactDescriptor) -> None:
        self.descriptors[descriptor.reference] = descriptor

    def remove(self, reference: SourceReference) -> None:
        self.descriptors.pop(reference, None)

    def get(self, reference: SourceReference) -> ArtifactDescriptor | None:
        return self.descriptors.get(reference)

    def find_by_key(self, keys: tuple[str, ...]) -> tuple[ArtifactDescriptor, ...]:
        found: list[ArtifactDescriptor] = []
        for descriptor in self.descriptors.values():
            if any(key in descriptor.external_keys for key in keys):
                found.append(descriptor)
        return tuple(found)

    def list_for_scope(
        self, *, source_type: str | None = None
    ) -> tuple[ArtifactDescriptor, ...]:
        return tuple(self.descriptors.values())


@dataclass
class _ChunkReader:
    texts: dict[SourceReference, str] = field(default_factory=dict)

    def list_source_chunks(
        self,
        reference: SourceReference,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> ChunkPage:
        del offset
        text = self.texts.get(reference, reference.source_id)
        chunk = DocumentChunk(
            metadata=SourceMetadata(reference, title=reference.source_id),
            index=0,
            content=text,
        )
        chunks = (chunk,) if limit is None or limit > 0 else ()
        return ChunkPage(chunks=chunks, has_more=False)


@dataclass
class _Rels:
    views: list[RelationshipView] = field(default_factory=list)

    def execute(self, project_id, artifact_key, filters=None):  # type: ignore[no-untyped-def]
        del project_id, artifact_key, filters
        return tuple(self.views)


@dataclass
class _Retrieve:
    def execute(self, request: RetrieveRequest) -> RetrieveResponse:
        del request
        return RetrieveResponse(hits=())


@dataclass
class _Vocab:
    contexts: tuple[str, ...] = ("business", "api_contract", "testing")


@dataclass
class _Sync:
    rows: tuple[AssociationSyncStatus, ...] = ()
    fail: bool = False

    def statuses_for(self, project_id, associations):  # type: ignore[no-untyped-def]
        del project_id
        if self.fail:
            raise RuntimeError("sync adapter down")
        wanted = {a.scope for a in associations}
        return tuple(row for row in self.rows if row.scope in wanted)


_NOW = datetime(2024, 1, 1, tzinfo=UTC)


def _doc(reference: SourceReference, revision: str = "r1") -> CatalogDocument:
    return CatalogDocument(
        reference=reference,
        file_name=reference.source_id,
        title=reference.source_id,
        content_format="text",
        status=CatalogStatus.READY,
        created_at=_NOW,
        updated_at=_NOW,
        chunk_count=1,
        error=None,
        revision=revision,
    )


def _assoc(*roles: str, value: str = "PROJ") -> SourceAssociation:
    return SourceAssociation(
        project_id="prj_proj",
        scope=SourceScope(
            connector_id="jira-1",
            scope_kind="project_key",
            scope_value=value,
        ),
        roles=roles or ("business",),
        state=AssociationState.CONFIRMED,
        evidence=(),
        created_by="alice",
        version=1,
    )


def _view(
    *,
    object_id: str,
    object_key: str,
    freshness: str = FRESHNESS_CURRENT,
    contexts: tuple[str, ...] = ("business",),
) -> RelationshipView:
    neighbour = RelationshipEndpointView(
        kind="artifact",
        key=object_key,
        source_type="jira",
        source_id=object_id,
        part_key=None,
        contexts=contexts,
    )
    subject = RelationshipEndpointView(
        kind="artifact",
        key="PROJ-1",
        source_type="jira",
        source_id="jira:PROJ-1",
        part_key=None,
        contexts=("business",),
    )
    return RelationshipView(
        relationship_id=f"rel-{object_id}",
        project_id="prj_proj",
        relation_type="related_to",
        direction="outward",
        subject=subject,
        object=neighbour,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=freshness,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type="jira",
                source_id=object_id,
                revision="r1",
                locator="link",
                extractor_id="jira_explicit_links",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type="related_to",
    )


def _build(
    *,
    index: _Index,
    catalog: InMemoryDocumentCatalog,
    associations: tuple[SourceAssociation, ...] = (),
    rels: _Rels | None = None,
    sync: _Sync | None = None,
    policies: ContextSelectionPolicyRegistry | None = None,
    vocab: _Vocab | None = None,
) -> AssembleProjectContext:
    assoc_list = associations or (_assoc("business", "api_contract", "testing"),)
    lookup = LookupArtifacts(
        index,
        catalog,
        project_ids_for=lambda _ref: ("prj_proj",),
    )
    return AssembleProjectContext(
        read_check=lambda _c, _p: True,
        lookup=lookup,
        list_relationships=rels or _Rels(),
        retrieve=_Retrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=_ChunkReader(),
        associations_for=lambda _ref, _pid: assoc_list,
        associations_for_project=lambda _pid: assoc_list,
        vocabulary=vocab if vocab is not None else _Vocab(),
        sync_status=sync,
        policies=policies or ContextSelectionPolicyRegistry(policies={}),
        max_input_length=1000,
    )


def test_available_when_current_anchor_evidence() -> None:
    index = _Index()
    story = _descriptor("jira:PROJ-1", "PROJ-1")
    index.upsert(story)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(story.reference))
    use_case = _build(index=index, catalog=catalog)
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-1",),
        )
    )
    assert bundle.context_status["business"].status is ContextOutcome.AVAILABLE
    assert bundle.context_status["api_contract"].status is ContextOutcome.EMPTY


def test_not_associated_when_role_missing() -> None:
    index = _Index()
    story = _descriptor("jira:PROJ-1", "PROJ-1")
    index.upsert(story)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(story.reference))
    use_case = _build(
        index=index,
        catalog=catalog,
        associations=(_assoc("business"),),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-1",),
        )
    )
    assert bundle.context_status["api_contract"].status is ContextOutcome.NOT_ASSOCIATED
    assert bundle.context_status["api_contract"].associations == ()


def test_stale_only_from_stale_relationship() -> None:
    index = _Index()
    story = _descriptor("jira:PROJ-1", "PROJ-1", contexts=("testing",))
    neighbour = _descriptor("jira:PROJ-2", "PROJ-2", contexts=("testing",))
    index.upsert(story)
    index.upsert(neighbour)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(story.reference))
    catalog.upsert(_doc(neighbour.reference))
    use_case = _build(
        index=index,
        catalog=catalog,
        associations=(_assoc("testing"),),
        rels=_Rels(
            views=[
                _view(
                    object_id="jira:PROJ-2",
                    object_key="PROJ-2",
                    freshness=FRESHNESS_STALE,
                    contexts=("testing",),
                )
            ]
        ),
        vocab=_Vocab(contexts=("testing",)),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-1",),
        )
    )
    # Anchor itself is current testing evidence → available wins over stale neighbour.
    assert bundle.context_status["testing"].status is ContextOutcome.AVAILABLE


def test_stale_only_when_only_stale_neighbour() -> None:
    index = _Index()
    # Anchor in business; stale neighbour carries testing.
    story = _descriptor("jira:PROJ-1", "PROJ-1", contexts=("business",))
    neighbour = _descriptor("jira:PROJ-2", "PROJ-2", contexts=("testing",))
    index.upsert(story)
    index.upsert(neighbour)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(story.reference))
    catalog.upsert(_doc(neighbour.reference))
    use_case = _build(
        index=index,
        catalog=catalog,
        associations=(_assoc("business", "testing"),),
        rels=_Rels(
            views=[
                _view(
                    object_id="jira:PROJ-2",
                    object_key="PROJ-2",
                    freshness=FRESHNESS_STALE,
                    contexts=("testing",),
                )
            ]
        ),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-1",),
        )
    )
    assert bundle.context_status["business"].status is ContextOutcome.AVAILABLE
    assert bundle.context_status["testing"].status is ContextOutcome.STALE_ONLY


def test_unsupported_malformed_anchor() -> None:
    index = _Index()
    broken = _descriptor(
        "jira:API-1",
        "API-1",
        contexts=("api_contract",),
        diagnostic="unsupported",
    )
    index.upsert(broken)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(broken.reference))
    use_case = _build(
        index=index,
        catalog=catalog,
        associations=(_assoc("api_contract"),),
        vocab=_Vocab(contexts=("api_contract",)),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("API-1",),
        )
    )
    assert bundle.context_status["api_contract"].status is ContextOutcome.UNSUPPORTED
    assert any(
        row.diagnostic == "unsupported"
        for row in bundle.context_status["api_contract"].associations
    )


def test_excluded_by_purpose() -> None:
    index = _Index()
    story = _descriptor("jira:PROJ-1", "PROJ-1", contexts=("business", "testing"))
    index.upsert(story)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(story.reference))
    policy = ContextSelectionPolicy(
        purpose="coverage_gap",
        contexts={
            "testing": ContextRoleBudget(evidence_roles=("anchor",)),
            "business": ContextRoleBudget(evidence_roles=()),
        },
    )
    use_case = _build(
        index=index,
        catalog=catalog,
        associations=(_assoc("business", "testing"),),
        policies=ContextSelectionPolicyRegistry(policies={"coverage_gap": policy}),
        vocab=_Vocab(contexts=("business", "testing")),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-1",),
            purpose="coverage_gap",
        )
    )
    assert bundle.context_status["business"].status is ContextOutcome.EXCLUDED_BY_PURPOSE
    assert bundle.context_status["testing"].status is ContextOutcome.AVAILABLE


def test_sync_failed_preserves_previous_as_of() -> None:
    index = _Index()
    story = _descriptor("jira:PROJ-1", "PROJ-1")
    index.upsert(story)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(story.reference))
    assoc = _assoc("business")
    synced_at = datetime(2024, 6, 1, tzinfo=UTC)
    sync = _Sync(
        rows=(
            AssociationSyncStatus(
                scope=assoc.scope,
                last_synced_at=synced_at,
                revision="rev-ok",
                last_sync_outcome=SyncOutcome.FAILED,
            ),
        )
    )
    use_case = _build(
        index=index,
        catalog=catalog,
        associations=(assoc,),
        sync=sync,
        vocab=_Vocab(contexts=("business",)),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-1",),
        )
    )
    row = bundle.context_status["business"].associations[0]
    assert row.last_sync_outcome is SyncOutcome.FAILED
    assert row.last_synced_at == synced_at
    assert row.revision == "rev-ok"


def test_sync_adapter_failure_fail_closed_unknown() -> None:
    index = _Index()
    story = _descriptor("jira:PROJ-1", "PROJ-1")
    index.upsert(story)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(story.reference))
    assoc = _assoc("business")
    use_case = _build(
        index=index,
        catalog=catalog,
        associations=(assoc,),
        sync=_Sync(fail=True),
        vocab=_Vocab(contexts=("business",)),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-1",),
        )
    )
    row = bundle.context_status["business"].associations[0]
    assert row.last_sync_outcome is SyncOutcome.UNKNOWN
    assert row.last_synced_at is None
    assert row.revision is None


def test_requirement_status_frontend_reports_as_of() -> None:
    """AC16: under requirement_status, context_status.frontend reports as_of."""
    index = _Index()
    ui = _descriptor(
        "drive:ui-1",
        "CancelOrderButton",
        contexts=("frontend",),
        source_type="google_drive",
    )
    index.upsert(ui)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(ui.reference))
    assoc = SourceAssociation(
        project_id="prj_proj",
        scope=SourceScope(
            connector_id="drive-1",
            scope_kind="folder",
            scope_value="acme/proj-web",
        ),
        roles=("frontend",),
        state=AssociationState.CONFIRMED,
        evidence=(),
        created_by="alice",
        version=1,
    )
    synced_at = datetime(2024, 7, 15, tzinfo=UTC)
    policy = ContextSelectionPolicy(
        purpose="requirement_status",
        contexts={
            "frontend": ContextRoleBudget(evidence_roles=("implementation",)),
            "business": ContextRoleBudget(evidence_roles=("behaviour",)),
        },
    )
    use_case = _build(
        index=index,
        catalog=catalog,
        associations=(assoc,),
        sync=_Sync(
            rows=(
                AssociationSyncStatus(
                    scope=assoc.scope,
                    last_synced_at=synced_at,
                    revision="drive-rev-3",
                    last_sync_outcome=SyncOutcome.SUCCEEDED,
                ),
            )
        ),
        policies=ContextSelectionPolicyRegistry(
            policies={"requirement_status": policy}
        ),
        vocab=_Vocab(contexts=("frontend", "business")),
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("CancelOrderButton",),
            purpose="requirement_status",
        )
    )
    entry = bundle.context_status["frontend"]
    assert entry.status is ContextOutcome.AVAILABLE
    assert len(entry.associations) == 1
    assert entry.associations[0].last_synced_at == synced_at
    assert entry.associations[0].revision == "drive-rev-3"
    assert entry.associations[0].last_sync_outcome is SyncOutcome.SUCCEEDED


def test_budget_truncation_does_not_empty_available_status() -> None:
    index = _Index()
    story = _descriptor("jira:PROJ-1", "PROJ-1")
    related = _descriptor("jira:PROJ-2", "PROJ-2")
    index.upsert(story)
    index.upsert(related)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(story.reference))
    catalog.upsert(_doc(related.reference))
    chunks = _ChunkReader(
        texts={
            story.reference: "x" * 200,
            related.reference: "y" * 200,
        }
    )
    assoc_list = (_assoc("business"),)
    lookup = LookupArtifacts(
        index, catalog, project_ids_for=lambda _ref: ("prj_proj",)
    )
    use_case = AssembleProjectContext(
        read_check=lambda _c, _p: True,
        lookup=lookup,
        list_relationships=_Rels(
            views=[
                _view(
                    object_id="jira:PROJ-2",
                    object_key="PROJ-2",
                    freshness=FRESHNESS_CURRENT,
                )
            ]
        ),
        retrieve=_Retrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=chunks,
        associations_for=lambda _ref, _pid: assoc_list,
        associations_for_project=lambda _pid: assoc_list,
        vocabulary=_Vocab(contexts=("business",)),
        max_input_length=1000,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-1",),
            token_budget=50,
        )
    )
    assert bundle.trace.truncated_sections
    assert bundle.context_status["business"].status is ContextOutcome.AVAILABLE


@dataclass
class _Memory:
    items: tuple[ApprovedMemoryItem, ...] = ()

    def list_approved(self, project_id: str) -> tuple[ApprovedMemoryItem, ...]:
        if project_id != "prj_proj":
            return ()
        return self.items


def test_duplicate_key_conflict_on_bundle_with_resolution() -> None:
    index = _Index()
    a = _descriptor("jira:PROJ-1", "PROJ-1")
    b = _descriptor("jira:PROJ-1b", "PROJ-1")
    index.upsert(a)
    index.upsert(b)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(a.reference))
    catalog.upsert(_doc(b.reference))
    memory = _Memory(
        items=(
            ApprovedMemoryItem(
                item_id="dec_dup",
                text="Both keys accepted",
                review_state="current",
                cites=(
                    ConflictCitation("jira", "jira:PROJ-1", "r1"),
                    ConflictCitation("jira", "jira:PROJ-1b", "r1"),
                ),
            ),
        )
    )
    assoc_list = (_assoc("business"),)
    lookup = LookupArtifacts(
        index, catalog, project_ids_for=lambda _ref: ("prj_proj",)
    )
    use_case = AssembleProjectContext(
        read_check=lambda _c, _p: True,
        lookup=lookup,
        list_relationships=_Rels(),
        retrieve=_Retrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=_ChunkReader(),
        associations_for=lambda _ref, _pid: assoc_list,
        associations_for_project=lambda _pid: assoc_list,
        vocabulary=_Vocab(contexts=("business",)),
        memory=memory,
        max_input_length=1000,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-1",),
        )
    )
    assert any(c.kind == KIND_DUPLICATE_KEY for c in bundle.conflicts)
    conflict = next(c for c in bundle.conflicts if c.kind == KIND_DUPLICATE_KEY)
    assert conflict.resolution is not None
    assert conflict.resolution.decision_ids == ("dec_dup",)
    assert "conflicts_detected" in bundle.trace.steps


def test_memory_from_other_project_cannot_resolve() -> None:
    index = _Index()
    a = _descriptor("jira:PROJ-1", "PROJ-1")
    b = _descriptor("jira:PROJ-1b", "PROJ-1")
    index.upsert(a)
    index.upsert(b)
    catalog = InMemoryDocumentCatalog()
    catalog.upsert(_doc(a.reference))
    catalog.upsert(_doc(b.reference))

    class _CrossProjectMemory:
        def list_approved(self, project_id: str) -> tuple[ApprovedMemoryItem, ...]:
            if project_id != "prj_proj":
                return (
                    ApprovedMemoryItem(
                        item_id="dec_leak",
                        text="leak",
                        review_state="current",
                        cites=(
                            ConflictCitation("jira", "jira:PROJ-1", "r1"),
                            ConflictCitation("jira", "jira:PROJ-1b", "r1"),
                        ),
                    ),
                )
            return ()

    assoc_list = (_assoc("business"),)
    lookup = LookupArtifacts(
        index, catalog, project_ids_for=lambda _ref: ("prj_proj",)
    )
    use_case = AssembleProjectContext(
        read_check=lambda _c, _p: True,
        lookup=lookup,
        list_relationships=_Rels(),
        retrieve=_Retrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=_ChunkReader(),
        associations_for=lambda _ref, _pid: assoc_list,
        associations_for_project=lambda _pid: assoc_list,
        vocabulary=_Vocab(contexts=("business",)),
        memory=_CrossProjectMemory(),
        max_input_length=1000,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=_caller(),
            anchors=("PROJ-1",),
        )
    )
    conflict = next(c for c in bundle.conflicts if c.kind == KIND_DUPLICATE_KEY)
    assert conflict.resolution is None
