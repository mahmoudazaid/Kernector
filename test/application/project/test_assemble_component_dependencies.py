"""AssembleProjectContext component_dependencies (#676 AC14)."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

import yaml

from application.artifact.lookup import LookupArtifacts
from application.contracts import RetrieveRequest, RetrieveResponse
from application.project.assemble_context import (
    AssembleProjectContext,
    AssembleProjectContextRequest,
)
from domain.artifact.kinds import ArtifactKind
from domain.artifact.models import (
    ArtifactDescriptor,
    ArtifactPart,
    ArtifactRef,
    ContextAssignment,
)
from domain.auth.principal import Principal
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ChunkPage,
    DocumentChunk,
    ScoredChunk,
    SourceIdentity,
    SourceMetadata,
    SourceReference,
)
from domain.project.access import ProjectAccessCaller
from domain.project.context_outcomes import ContextOutcome
from domain.project.errors import ProjectAccessDeniedError
from domain.project.selection_policy import (
    ContextRoleBudget,
    ContextSelectionPolicy,
    ContextSelectionPolicyRegistry,
)
from domain.project.models import (
    AssociationState,
    COMPONENT_REASON_ASSOCIATION_DEFAULT,
    ComponentMember,
    ProjectComponent,
    SourceAssociation,
    SourceScope,
)
from domain.relationship.models import (
    FRESHNESS_CURRENT,
    FRESHNESS_REMOVED,
    FRESHNESS_STALE,
    ORIGIN_DETERMINISTIC,
    ORIGIN_INFERRED,
    VERIFICATION_REJECTED,
    VERIFICATION_UNVERIFIED,
    VERIFICATION_VERIFIED,
    EvidenceRef,
    Relationship,
    UnresolvedKey,
)
from infrastructure.connectors.google_drive.project_scope import (
    GoogleDriveSourceScopeResolver,
)
from infrastructure.project.token_counter import CharacterTokenCounter
from test.document_doubles import InMemoryDocumentCatalog
from test.fixtures.project_intelligence.loader import read_text

_NOW = datetime(2026, 10, 1, tzinfo=UTC)
_PROJECT = "prj_proj"
_PAY_PROJECT = "prj_pay"
_WEB_ID = "cmp_proj_web"
_ORDERS_ID = "cmp_proj_orders"
_PAY_ID = "cmp_pay_web"
_REL_ID = "rel_orders_ts_cancel"
_PAY_REL_ID = "rel_pay_web_cancel"
_INFERRED_REL_ID = "rel_orders_inferred"
_CONFIRMED_INFERRED_REL_ID = "rel_orders_confirmed_inferred"
_ORDERS_TS = SourceReference(
    "github:acme/proj-web/lib/api/orders.ts", "github"
)
_OPENAPI = SourceReference("github:acme/proj-orders/api/openapi.yaml", "github")
_PAY_TSX = SourceReference("github:acme/pay-web/CancelButton.tsx", "github")
_STORY = SourceReference("jira:PROJ-123", "jira")


def _caller() -> ProjectAccessCaller:
    return ProjectAccessCaller(
        principal=Principal(user_id="usr_1", username="alice"),
        workspace_id="ws-a",
    )


def _gold_labels() -> dict[str, str]:
    payload = yaml.safe_load(read_text("gold/components.yaml"))
    return dict(payload["artifacts"])


def _component_id_for_label(label: str) -> str:
    return {
        "proj-web": _WEB_ID,
        "proj-orders": _ORDERS_ID,
        "pay-web": _PAY_ID,
    }[label]


def _catalog_doc(
    reference: SourceReference,
    *,
    revision: str = "r1",
    status: CatalogStatus = CatalogStatus.READY,
) -> CatalogDocument:
    return CatalogDocument(
        reference=reference,
        file_name=reference.source_id,
        title=reference.source_id,
        content_format="text",
        status=status,
        created_at=_NOW,
        updated_at=_NOW,
        chunk_count=1,
        error=None,
        revision=revision,
    )


def _assoc(project_id: str = _PROJECT) -> SourceAssociation:
    return SourceAssociation(
        project_id=project_id,
        scope=SourceScope(
            connector_id="github-1",
            scope_kind="repo",
            scope_value="acme/proj-web",
        ),
        roles=("frontend",),
        state=AssociationState.CONFIRMED,
        evidence=(),
        created_by="alice",
        version=1,
    )


def _component(
    component_id: str, project_id: str, name: str, repo: str
) -> ProjectComponent:
    return ProjectComponent(
        component_id=component_id,
        project_id=project_id,
        name=name,
        members=(
            ComponentMember(
                SourceScope(
                    connector_id="github-1",
                    scope_kind="repo",
                    scope_value=repo,
                ),
                "",
            ),
        ),
        reason=COMPONENT_REASON_ASSOCIATION_DEFAULT,
        version=1,
    )


def _descriptor(
    reference: SourceReference,
    key: str,
    *,
    kind: str,
    component_ids: tuple[str, ...],
    parts: tuple[ArtifactPart, ...] = (),
    contexts: tuple[str, ...] = ("frontend",),
) -> ArtifactDescriptor:
    return ArtifactDescriptor(
        reference=reference,
        revision="r1",
        kind=kind,
        contexts=tuple(ContextAssignment(item, "role_default") for item in contexts),
        component_ids=component_ids,
        external_keys=(key,),
        parts=parts,
        title=key,
    )


def _relationship(
    *,
    relationship_id: str,
    project_id: str,
    subject: ArtifactRef | UnresolvedKey,
    obj: ArtifactRef | UnresolvedKey,
    evidence_source: SourceReference,
    origin: str = ORIGIN_DETERMINISTIC,
    verification: str = VERIFICATION_VERIFIED,
    freshness: str = FRESHNESS_CURRENT,
    needs_reconfirmation: bool = False,
    evidence_revision: str = "r1",
) -> Relationship:
    return Relationship(
        relationship_id=relationship_id,
        project_id=project_id,
        subject=subject,
        relation_type="references",
        object=obj,
        origin=origin,
        verification=verification,
        confidence=1.0,
        freshness=freshness,
        evidence=(
            EvidenceRef(
                source=evidence_source,
                revision=evidence_revision,
                locator="call",
                extractor_id="key_mention.header",
            ),
        ),
        first_seen_at="2026-10-01T12:00:00Z",
        last_verified_at="2026-10-01T12:00:00Z",
        needs_reconfirmation=needs_reconfirmation,
        decision_actor="alice" if origin == "inferred" and verification == "verified" else None,
        decision_at=(
            "2026-10-01T12:00:00Z"
            if origin == "inferred" and verification == "verified"
            else None
        ),
    )


@dataclass
class _Index:
    descriptors: dict[SourceReference, ArtifactDescriptor] = field(
        default_factory=dict
    )

    def upsert(self, descriptor: ArtifactDescriptor) -> None:
        self.descriptors[descriptor.reference] = descriptor

    def get(self, reference: SourceReference) -> ArtifactDescriptor | None:
        return self.descriptors.get(reference)

    def find_by_key(self, keys: tuple[str, ...]) -> tuple[ArtifactDescriptor, ...]:
        found: list[ArtifactDescriptor] = []
        for descriptor in self.descriptors.values():
            if any(key in descriptor.external_keys for key in keys):
                found.append(descriptor)
            if any(
                part.part_key in keys or part.operation_id in keys
                for part in descriptor.parts
            ):
                found.append(descriptor)
        return tuple(found)

    def list_for_scope(
        self, *, source_type: str | None = None
    ) -> tuple[ArtifactDescriptor, ...]:
        del source_type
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
        text = self.texts.get(reference)
        if text is None:
            return ChunkPage(chunks=(), has_more=False)
        chunk = DocumentChunk(
            metadata=SourceMetadata(reference, title=reference.source_id),
            index=0,
            content=text,
        )
        chunks = (chunk,) if limit is None or limit > 0 else ()
        return ChunkPage(chunks=chunks, has_more=False)


@dataclass
class _RecordingRels:
    calls: int = 0

    def execute(self, project_id, key, *, filters=None):  # type: ignore[no-untyped-def]
        del project_id, key, filters
        self.calls += 1
        return ()


@dataclass
class _RecordingRetrieve:
    calls: int = 0

    def execute(self, request: RetrieveRequest) -> RetrieveResponse:
        del request
        self.calls += 1
        return RetrieveResponse(hits=())


@dataclass
class _ProjectRels:
    calls: int = 0
    rows: tuple[Relationship, ...] = ()

    def __call__(self, project_id: str) -> tuple[Relationship, ...]:
        del project_id
        self.calls += 1
        return self.rows


@dataclass
class _Components:
    calls: int = 0
    by_project: dict[str, tuple[ProjectComponent, ...]] = field(
        default_factory=dict
    )

    def __call__(self, project_id: str) -> tuple[ProjectComponent, ...]:
        self.calls += 1
        return self.by_project.get(project_id, ())


@dataclass
class _LiveIds:
    calls: int = 0
    ids: dict[SourceReference, tuple[str, ...]] = field(default_factory=dict)

    def __call__(self, reference: SourceReference) -> tuple[str, ...]:
        self.calls += 1
        return self.ids.get(reference, ())


def _ac14_world(
    *,
    read_ok: bool = True,
    policies: ContextSelectionPolicyRegistry | None = None,
) -> tuple[
    AssembleProjectContext,
    _ProjectRels,
    _Components,
    _LiveIds,
    _RecordingRels,
    _RecordingRetrieve,
    _Index,
]:
    labels = _gold_labels()
    assert labels["acme/proj-web/lib/api/orders.ts"] == "proj-web"
    assert labels["acme/proj-orders/api/openapi.yaml"] == "proj-orders"
    assert labels["acme/pay-web/CancelButton.tsx"] == "pay-web"
    assert "Cancel" in read_text("acme/pay-web/CancelButton.tsx")
    assert "cancelOrder" in read_text("acme/proj-web/lib/api/orders.ts")

    index = _Index()
    story = _descriptor(
        _STORY,
        "PROJ-123",
        kind=ArtifactKind.STORY,
        component_ids=(),
        contexts=("business",),
    )
    orders_ts = _descriptor(
        _ORDERS_TS,
        "lib/api/orders.ts",
        kind=ArtifactKind.CODE_FILE,
        component_ids=(_WEB_ID,),
    )
    openapi = _descriptor(
        _OPENAPI,
        "openapi.yaml",
        kind=ArtifactKind.API_SPEC,
        component_ids=(_ORDERS_ID,),
        parts=(
            ArtifactPart(
                kind=ArtifactKind.API_OPERATION,
                part_key="cancelOrder",
                operation_id="cancelOrder",
            ),
        ),
        contexts=("api_contract",),
    )
    pay = _descriptor(
        _PAY_TSX,
        "CancelButton.tsx",
        kind=ArtifactKind.CODE_FILE,
        component_ids=(_PAY_ID,),
    )
    for descriptor in (story, orders_ts, openapi, pay):
        index.upsert(descriptor)

    catalog = InMemoryDocumentCatalog()
    for reference in (_STORY, _ORDERS_TS, _OPENAPI, _PAY_TSX):
        catalog.upsert(_catalog_doc(reference))

    chunks = _ChunkReader(
        texts={
            _STORY: "Cancel an unpaid order",
            _ORDERS_TS: read_text("acme/proj-web/lib/api/orders.ts"),
            _OPENAPI: read_text("acme/proj-orders/api/openapi.yaml"),
            _PAY_TSX: read_text("acme/pay-web/CancelButton.tsx"),
        }
    )
    verified = _relationship(
        relationship_id=_REL_ID,
        project_id=_PROJECT,
        subject=ArtifactRef(_ORDERS_TS),
        obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
        evidence_source=_ORDERS_TS,
    )
    pay_edge = _relationship(
        relationship_id=_PAY_REL_ID,
        project_id=_PAY_PROJECT,
        subject=ArtifactRef(_PAY_TSX),
        obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
        evidence_source=_PAY_TSX,
    )
    rels = _RecordingRels()
    retrieve = _RecordingRetrieve()
    project_rels = _ProjectRels(rows=(verified, pay_edge))
    components = _Components(
        by_project={
            _PROJECT: (
                _component(_WEB_ID, _PROJECT, "proj-web", "acme/proj-web"),
                _component(
                    _ORDERS_ID, _PROJECT, "proj-orders", "acme/proj-orders"
                ),
            ),
            _PAY_PROJECT: (
                _component(_PAY_ID, _PAY_PROJECT, "pay-web", "acme/pay-web"),
            ),
        }
    )
    live_ids = _LiveIds(
        ids={
            _ORDERS_TS: (_WEB_ID,),
            _OPENAPI: (_ORDERS_ID,),
            _PAY_TSX: (_PAY_ID,),
        }
    )
    lookup = LookupArtifacts(
        index,
        catalog,
        project_ids_for=lambda ref: (
            (_PAY_PROJECT,) if ref == _PAY_TSX else (_PROJECT,)
        ),
    )
    use_case = AssembleProjectContext(
        read_check=lambda *_: read_ok,
        lookup=lookup,
        list_relationships=rels,  # type: ignore[arg-type]
        retrieve=retrieve,
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=chunks,
        associations_for=lambda ref, project_id: (
            (_assoc(project_id),)
            if (ref == _PAY_TSX) == (project_id == _PAY_PROJECT)
            else ()
        ),
        max_input_length=100,
        policies=policies,
        list_project_relationships=project_rels,
        components_for_project=components,
        component_ids_for=live_ids,
    )
    return use_case, project_rels, components, live_ids, rels, retrieve, index


def test_ac14_component_dependencies_cite_proj_web_to_proj_orders() -> None:
    use_case, *_rest = _ac14_world()
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=_caller(),
            anchors=("PROJ-123",),
            query="cancel order",
            token_budget=10_000,
        )
    )
    match = [
        item
        for item in bundle.component_dependencies
        if item.from_name == "proj-web" and item.to_name == "proj-orders"
    ]
    assert match
    assert match[0].from_component_id == _WEB_ID
    assert match[0].to_component_id == _ORDERS_ID
    assert _REL_ID in match[0].relationship_ids
    assert match[0].verification == "verified"
    for item in bundle.component_dependencies:
        assert "pay-web" not in (item.from_name, item.to_name)
        assert _PAY_ID not in (item.from_component_id, item.to_component_id)
        assert _PAY_REL_ID not in item.relationship_ids


def test_access_denied_skips_component_dependency_ports() -> None:
    (
        use_case,
        project_rels,
        components,
        live_ids,
        rels,
        retrieve,
        _index,
    ) = _ac14_world(read_ok=False)
    try:
        use_case.execute(
            AssembleProjectContextRequest(
                project_id=_PROJECT,
                caller=_caller(),
                anchors=("PROJ-123",),
            )
        )
    except ProjectAccessDeniedError:
        pass
    else:
        raise AssertionError("expected ProjectAccessDeniedError")
    assert project_rels.calls == 0
    assert components.calls == 0
    assert live_ids.calls == 0
    assert rels.calls == 0
    assert retrieve.calls == 0


def _inferred_world() -> AssembleProjectContext:
    use_case, project_rels, *_rest = _ac14_world()
    inferred = _relationship(
        relationship_id=_INFERRED_REL_ID,
        project_id=_PROJECT,
        subject=ArtifactRef(_ORDERS_TS),
        obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
        evidence_source=_ORDERS_TS,
        origin=ORIGIN_INFERRED,
        verification=VERIFICATION_UNVERIFIED,
    )
    confirmed = _relationship(
        relationship_id=_CONFIRMED_INFERRED_REL_ID,
        project_id=_PROJECT,
        subject=ArtifactRef(_ORDERS_TS),
        obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
        evidence_source=_ORDERS_TS,
        origin=ORIGIN_INFERRED,
        verification=VERIFICATION_VERIFIED,
    )
    project_rels.rows = (*project_rels.rows, inferred, confirmed)
    return use_case


def _request(*, include_inferred: bool) -> AssembleProjectContextRequest:
    return AssembleProjectContextRequest(
        project_id=_PROJECT,
        caller=_caller(),
        anchors=("PROJ-123",),
        query="cancel order",
        token_budget=10_000,
        include_inferred=include_inferred,
    )


def test_default_assemble_omits_unverified_inferred_dependencies() -> None:
    bundle = _inferred_world().execute(_request(include_inferred=False))
    ids = {
        rel_id
        for item in bundle.component_dependencies
        for rel_id in item.relationship_ids
    }
    assert _REL_ID in ids
    assert _CONFIRMED_INFERRED_REL_ID in ids
    assert _INFERRED_REL_ID not in ids
    assert all(
        item.verification == "verified" for item in bundle.component_dependencies
    )


def test_include_inferred_labels_unverified_edges_as_inferred() -> None:
    bundle = _inferred_world().execute(_request(include_inferred=True))
    inferred = [
        item
        for item in bundle.component_dependencies
        if _INFERRED_REL_ID in item.relationship_ids
    ]
    assert inferred
    assert inferred[0].verification == "inferred"
    assert inferred[0].from_name == "proj-web"
    assert inferred[0].to_name == "proj-orders"
    verified_ids = {
        rel_id
        for item in bundle.component_dependencies
        if item.verification == "verified"
        for rel_id in item.relationship_ids
    }
    assert _INFERRED_REL_ID not in verified_ids
    confirmed = [
        item
        for item in bundle.component_dependencies
        if _CONFIRMED_INFERRED_REL_ID in item.relationship_ids
    ]
    assert confirmed
    assert confirmed[0].verification == "verified"
    for item in bundle.component_dependencies:
        if item.verification == "inferred":
            assert item.verification != "verified"


def _request_budget(token_budget: int) -> AssembleProjectContextRequest:
    return AssembleProjectContextRequest(
        project_id=_PROJECT,
        caller=_caller(),
        anchors=("PROJ-123",),
        query="cancel order",
        token_budget=token_budget,
    )


def test_evidence_sections_remain_when_dependencies_are_computed() -> None:
    bundle = _ac14_world()[0].execute(_request_budget(10_000))
    assert bundle.anchors
    assert isinstance(bundle.verified_related, tuple)
    assert isinstance(bundle.inferred_related, tuple)
    assert isinstance(bundle.retrieved_evidence, tuple)
    assert isinstance(bundle.approved_memory, tuple)
    assert isinstance(bundle.conflicts, tuple)
    assert bundle.context_status is not None
    assert "component_dependencies_built" in bundle.trace.steps
    assert bundle.component_dependencies


def test_component_dependencies_are_deterministic() -> None:
    use_case = _ac14_world()[0]
    first = use_case.execute(_request_budget(10_000))
    second = use_case.execute(_request_budget(10_000))
    assert first.component_dependencies == second.component_dependencies
    assert first.trace.budget_used == second.trace.budget_used
    assert first.trace.budget_used <= first.trace.budget_limit


def test_tiny_budget_truncates_dependencies_without_dropping_evidence_contract() -> None:
    full = _ac14_world()[0].execute(_request_budget(10_000))
    assert full.component_dependencies
    citation = "proj-web->proj-orders verified rel_orders_ts_cancel"
    dep_cost = CharacterTokenCounter().count(citation)
    use_case, project_rels, *_rest = _ac14_world()
    project_rels.rows = tuple(
        row for row in project_rels.rows if row.project_id != _PROJECT
    )
    evidence_only = use_case.execute(_request_budget(10_000))
    assert full.trace.budget_used == evidence_only.trace.budget_used + dep_cost
    tight = _ac14_world()[0].execute(_request_budget(10))
    assert tight.project_id == _PROJECT
    assert isinstance(tight.anchors, tuple)
    assert tight.component_dependencies == ()
    assert "component_dependencies" in tight.trace.truncated_sections
    assert tight.trace.budget_used <= tight.trace.budget_limit
    assert not hasattr(tight, "complete_dependencies")


def test_empty_dependency_candidates_are_not_marked_truncated() -> None:
    use_case, project_rels, *_rest = _ac14_world()
    project_rels.rows = tuple(
        row for row in project_rels.rows if row.project_id != _PROJECT
    )
    bundle = use_case.execute(_request_budget(10_000))
    assert bundle.component_dependencies == ()
    assert "component_dependencies" not in bundle.trace.truncated_sections


def test_pay_project_bundle_excludes_proj_and_pay_decoy_names() -> None:
    bundle = _ac14_world()[0].execute(
        AssembleProjectContextRequest(
            project_id=_PAY_PROJECT,
            caller=_caller(),
            anchors=("PROJ-123",),
            query="cancel order",
            token_budget=10_000,
        )
    )
    for item in bundle.component_dependencies:
        assert "proj-web" not in (item.from_name, item.to_name)
        assert "proj-orders" not in (item.from_name, item.to_name)
        assert _REL_ID not in item.relationship_ids


def test_ineligible_edges_are_omitted_from_dependencies() -> None:
    use_case, project_rels, *_rest = _ac14_world()
    project_rels.rows = (
        _relationship(
            relationship_id="rel_rejected",
            project_id=_PROJECT,
            subject=ArtifactRef(_ORDERS_TS),
            obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
            evidence_source=_ORDERS_TS,
            verification=VERIFICATION_REJECTED,
        ),
        _relationship(
            relationship_id="rel_stale",
            project_id=_PROJECT,
            subject=ArtifactRef(_ORDERS_TS),
            obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
            evidence_source=_ORDERS_TS,
            freshness=FRESHNESS_STALE,
        ),
        _relationship(
            relationship_id="rel_removed",
            project_id=_PROJECT,
            subject=ArtifactRef(_ORDERS_TS),
            obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
            evidence_source=_ORDERS_TS,
            freshness=FRESHNESS_REMOVED,
        ),
        _relationship(
            relationship_id="rel_reconfirm",
            project_id=_PROJECT,
            subject=ArtifactRef(_ORDERS_TS),
            obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
            evidence_source=_ORDERS_TS,
            needs_reconfirmation=True,
        ),
        _relationship(
            relationship_id="rel_unresolved",
            project_id=_PROJECT,
            subject=ArtifactRef(_ORDERS_TS),
            obj=UnresolvedKey("PAY-123"),
            evidence_source=_ORDERS_TS,
        ),
        _relationship(
            relationship_id="rel_cross",
            project_id=_PROJECT,
            subject=ArtifactRef(_ORDERS_TS),
            obj=ArtifactRef(_PAY_TSX),
            evidence_source=_ORDERS_TS,
        ),
        _relationship(
            relationship_id="rel_invalidated",
            project_id=_PROJECT,
            subject=ArtifactRef(_ORDERS_TS),
            obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
            evidence_source=_ORDERS_TS,
            evidence_revision="invalidated",
        ),
        _relationship(
            relationship_id="rel_left_project",
            project_id=_PROJECT,
            subject=ArtifactRef(_ORDERS_TS),
            obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
            evidence_source=_PAY_TSX,
        ),
    )
    bundle = use_case.execute(_request_budget(10_000))
    assert bundle.component_dependencies == ()
    inferred_bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=_caller(),
            anchors=("PROJ-123",),
            query="cancel order",
            token_budget=10_000,
            include_inferred=True,
        )
    )
    assert inferred_bundle.component_dependencies == ()


def test_membership_fail_closed_when_ids_do_not_intersect() -> None:
    use_case, _rels, components, live_ids, _r, _ret, index = _ac14_world()
    live_ids.ids[_ORDERS_TS] = ()
    bundle = use_case.execute(_request_budget(10_000))
    assert bundle.component_dependencies == ()

    live_ids.ids[_ORDERS_TS] = (_ORDERS_ID,)
    bundle = use_case.execute(_request_budget(10_000))
    assert bundle.component_dependencies == ()

    components.by_project[_PROJECT] = (
        _component(_ORDERS_ID, _PROJECT, "proj-orders", "acme/proj-orders"),
    )
    live_ids.ids[_ORDERS_TS] = (_WEB_ID,)
    bundle = use_case.execute(_request_budget(10_000))
    assert bundle.component_dependencies == ()

    index.descriptors.pop(_ORDERS_TS)
    live_ids.ids[_ORDERS_TS] = (_WEB_ID,)
    components.by_project[_PROJECT] = (
        _component(_WEB_ID, _PROJECT, "proj-web", "acme/proj-web"),
        _component(_ORDERS_ID, _PROJECT, "proj-orders", "acme/proj-orders"),
    )
    bundle = use_case.execute(_request_budget(10_000))
    assert bundle.component_dependencies == ()


def test_multi_component_emits_distinct_cross_pairs() -> None:
    use_case, _rels, components, live_ids, _r, _ret, index = _ac14_world()
    extra_id = "cmp_proj_shared"
    components.by_project[_PROJECT] = (
        *components.by_project[_PROJECT],
        _component(extra_id, _PROJECT, "proj-shared", "acme/proj-shared"),
    )
    index.descriptors[_ORDERS_TS] = _descriptor(
        _ORDERS_TS,
        "lib/api/orders.ts",
        kind=ArtifactKind.CODE_FILE,
        component_ids=(_WEB_ID, extra_id),
    )
    live_ids.ids[_ORDERS_TS] = (_WEB_ID, extra_id)
    bundle = use_case.execute(_request_budget(10_000))
    pairs = {
        (item.from_name, item.to_name) for item in bundle.component_dependencies
    }
    assert ("proj-web", "proj-orders") in pairs
    assert ("proj-shared", "proj-orders") in pairs
    assert ("proj-web", "proj-shared") not in pairs


def test_grouping_keeps_direction_and_deduplicates_citations() -> None:
    use_case, project_rels, *_rest = _ac14_world()
    second = _relationship(
        relationship_id="rel_aaa_second",
        project_id=_PROJECT,
        subject=ArtifactRef(_ORDERS_TS),
        obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
        evidence_source=_ORDERS_TS,
    )
    reverse = _relationship(
        relationship_id="rel_reverse_orders",
        project_id=_PROJECT,
        subject=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
        obj=ArtifactRef(_ORDERS_TS),
        evidence_source=_OPENAPI,
    )
    project_rels.rows = (*project_rels.rows, second, reverse)
    bundle = use_case.execute(_request_budget(10_000))
    forward = [
        item
        for item in bundle.component_dependencies
        if item.from_name == "proj-web" and item.to_name == "proj-orders"
    ]
    backward = [
        item
        for item in bundle.component_dependencies
        if item.from_name == "proj-orders" and item.to_name == "proj-web"
    ]
    assert forward
    assert forward[0].relationship_ids == ("rel_aaa_second", _REL_ID)
    assert forward[0].relationship_count == 2
    assert backward
    assert backward[0].relationship_ids == ("rel_reverse_orders",)
    assert backward[0].relationship_count == 1
    names = [
        (item.from_name, item.to_name, item.verification)
        for item in bundle.component_dependencies
    ]
    assert names == sorted(names)


def _wrap_associations(use_case: AssembleProjectContext) -> dict[str, int]:
    inner = use_case._associations_for
    counts = {"calls": 0}

    def wrapped(reference: SourceReference, project_id: str):
        counts["calls"] += 1
        return inner(reference, project_id)

    use_case._associations_for = wrapped
    return counts


def test_dependency_port_calls_follow_distinct_references_not_edges() -> None:
    def _run(extra_edges: int) -> tuple[int, int, int, int]:
        use_case, project_rels, components, live_ids, *_rest = _ac14_world()
        extras = tuple(
            _relationship(
                relationship_id=f"rel_extra_{index:04d}",
                project_id=_PROJECT,
                subject=ArtifactRef(_ORDERS_TS),
                obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
                evidence_source=_ORDERS_TS,
            )
            for index in range(extra_edges)
        )
        project_rels.rows = (*project_rels.rows, *extras)
        assoc_counts = _wrap_associations(use_case)
        bundle = use_case.execute(_request_budget(10_000))
        assert bundle.component_dependencies
        return (
            live_ids.calls,
            assoc_counts["calls"],
            components.calls,
            project_rels.calls,
        )

    baseline_live, baseline_assoc, baseline_components, baseline_rels = _run(0)
    extra_live, extra_assoc, extra_components, extra_rels = _run(40)
    assert baseline_live == extra_live == 2
    assert baseline_assoc == extra_assoc
    assert baseline_components == extra_components == 1
    assert baseline_rels == extra_rels == 1


class _RepoResolver:
    """Map GitHub ``owner/repo:path`` catalog rows to repo scopes."""

    @property
    def scope_kinds(self) -> frozenset[str]:
        return frozenset({"repo"})

    @property
    def component_forming_scope_kinds(self) -> frozenset[str]:
        return frozenset({"repo"})

    def scopes_for(self, document: CatalogDocument) -> tuple[SourceScope, ...]:
        if document.connector_id is None:
            return ()
        repository, separator, path = document.reference.source_id.partition(":")
        if not separator or not path:
            return ()
        return (
            SourceScope(document.connector_id, "repo", repository),
        )

    def path_for(self, document: CatalogDocument) -> str | None:
        _repository, separator, path = document.reference.source_id.partition(":")
        if not separator or not path:
            return None
        return path


def test_dependency_scan_batches_project_reads_when_resolvers_are_wired() -> None:
    web_ts = SourceReference("acme/proj-web:lib/api/orders.ts", "github")
    orders_spec = SourceReference("acme/proj-orders:api/openapi.yaml", "github")
    extra_refs = tuple(
        SourceReference(f"acme/proj-web:lib/extra_{index:03d}.ts", "github")
        for index in range(40)
    )
    index = _Index()
    catalog = InMemoryDocumentCatalog()
    live_ids = _LiveIds(
        ids={
            web_ts: (_WEB_ID,),
            orders_spec: (_ORDERS_ID,),
            **{reference: (_WEB_ID,) for reference in extra_refs},
        }
    )
    assoc_calls = {"count": 0}

    def associations_for(
        reference: SourceReference, project_id: str
    ) -> tuple[SourceAssociation, ...]:
        del reference, project_id
        assoc_calls["count"] += 1
        return ()

    descriptors = (
        _descriptor(
            web_ts,
            "lib/api/orders.ts",
            kind=ArtifactKind.CODE_FILE,
            component_ids=(_WEB_ID,),
        ),
        _descriptor(
            orders_spec,
            "openapi.yaml",
            kind=ArtifactKind.API_SPEC,
            component_ids=(_ORDERS_ID,),
            parts=(
                ArtifactPart(
                    kind=ArtifactKind.API_OPERATION,
                    part_key="cancelOrder",
                    operation_id="cancelOrder",
                ),
            ),
            contexts=("api_contract",),
        ),
        *(
            _descriptor(
                reference,
                reference.source_id,
                kind=ArtifactKind.CODE_FILE,
                component_ids=(_WEB_ID,),
            )
            for reference in extra_refs
        ),
    )
    for descriptor in descriptors:
        index.upsert(descriptor)
        catalog.upsert(
            replace(_catalog_doc(descriptor.reference), connector_id="github-1")
        )
    project_rels = _ProjectRels(
        rows=(
            _relationship(
                relationship_id=_REL_ID,
                project_id=_PROJECT,
                subject=ArtifactRef(web_ts),
                obj=ArtifactRef(orders_spec, part_key="cancelOrder"),
                evidence_source=web_ts,
            ),
        )
    )
    components = _Components(
        by_project={
            _PROJECT: (
                _component(_WEB_ID, _PROJECT, "proj-web", "acme/proj-web"),
                _component(
                    _ORDERS_ID, _PROJECT, "proj-orders", "acme/proj-orders"
                ),
            )
        }
    )
    project_assocs = (
        SourceAssociation(
            project_id=_PROJECT,
            scope=SourceScope("github-1", "repo", "acme/proj-web"),
            roles=("frontend",),
            state=AssociationState.CONFIRMED,
            evidence=(),
            created_by="alice",
            version=1,
        ),
        SourceAssociation(
            project_id=_PROJECT,
            scope=SourceScope("github-1", "repo", "acme/proj-orders"),
            roles=("api_contract",),
            state=AssociationState.CONFIRMED,
            evidence=(),
            created_by="alice",
            version=1,
        ),
    )
    assoc_project_calls = {"count": 0}

    def associations_for_project(
        project_id: str,
    ) -> tuple[SourceAssociation, ...]:
        del project_id
        assoc_project_calls["count"] += 1
        return project_assocs

    lookup = LookupArtifacts(
        index,
        catalog,
        project_ids_for=lambda _ref: (_PROJECT,),
    )
    use_case = AssembleProjectContext(
        read_check=lambda *_: True,
        lookup=lookup,
        list_relationships=_RecordingRels(),  # type: ignore[arg-type]
        retrieve=_RecordingRetrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=_ChunkReader(
            texts={
                web_ts: "cancelOrder",
                orders_spec: "cancelOrder",
            }
        ),
        associations_for=associations_for,
        associations_for_project=associations_for_project,
        scope_resolvers={"github": _RepoResolver()},
        max_input_length=100,
        list_project_relationships=project_rels,
        components_for_project=components,
        component_ids_for=live_ids,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=_caller(),
            anchors=(),
            query="cancel order",
            token_budget=10_000,
        )
    )
    match = [
        item
        for item in bundle.component_dependencies
        if item.from_name == "proj-web" and item.to_name == "proj-orders"
    ]
    assert match
    assert _REL_ID in match[0].relationship_ids
    assert live_ids.calls == 0
    assert assoc_calls["count"] == 0
    assert assoc_project_calls["count"] == 1
    assert components.calls == 1


def _drive_component(
    component_id: str, name: str, folder: str
) -> ProjectComponent:
    return ProjectComponent(
        component_id=component_id,
        project_id=_PROJECT,
        name=name,
        members=(
            ComponentMember(
                SourceScope(
                    connector_id="drive",
                    scope_kind="drive_folder",
                    scope_value=folder,
                ),
                "",
            ),
        ),
        reason=COMPONENT_REASON_ASSOCIATION_DEFAULT,
        version=1,
    )


def test_dependency_scan_loads_drive_identities_once_per_assemble() -> None:
    web_file = SourceReference("drive-web-orders.ts", "google_drive")
    orders_file = SourceReference("drive-orders-openapi.yaml", "google_drive")
    extra_refs = tuple(
        SourceReference(f"drive-web-extra-{index:03d}.ts", "google_drive")
        for index in range(40)
    )
    all_web = (web_file, *extra_refs)
    all_files = (*all_web, orders_file)
    calls: list[str] = []

    class _Identities:
        def for_connection(self, connector_id: str) -> tuple[SourceIdentity, ...]:
            calls.append(connector_id)
            rows: list[SourceIdentity] = []
            for reference in all_files:
                folder = (
                    "folder-orders"
                    if reference == orders_file
                    else "folder-web"
                )
                rows.append(
                    SourceIdentity(
                        reference=reference,
                        connector_id=connector_id,
                        scope=f"gdrive:root:{folder}",
                        external_id=f"gdrive:file:{reference.source_id}",
                        locator=reference.source_id,
                        state="active",
                        first_seen_at=_NOW,
                        last_seen_at=_NOW,
                        removed_at=None,
                    )
                )
            return tuple(rows)

    index = _Index()
    catalog = InMemoryDocumentCatalog()
    live_ids = _LiveIds(
        ids={
            **{reference: (_WEB_ID,) for reference in all_web},
            orders_file: (_ORDERS_ID,),
        }
    )
    descriptors = (
        *(
            _descriptor(
                reference,
                reference.source_id,
                kind=ArtifactKind.CODE_FILE,
                component_ids=(_WEB_ID,),
            )
            for reference in all_web
        ),
        _descriptor(
            orders_file,
            "openapi.yaml",
            kind=ArtifactKind.API_SPEC,
            component_ids=(_ORDERS_ID,),
        ),
    )
    for descriptor in descriptors:
        index.upsert(descriptor)
        catalog.upsert(
            replace(_catalog_doc(descriptor.reference), connector_id="drive")
        )
    project_rels = _ProjectRels(
        rows=tuple(
            _relationship(
                relationship_id=f"rel_drive_{index_no:02d}",
                project_id=_PROJECT,
                subject=ArtifactRef(reference),
                obj=ArtifactRef(orders_file),
                evidence_source=reference,
            )
            for index_no, reference in enumerate(all_web)
        )
    )
    components = _Components(
        by_project={
            _PROJECT: (
                _drive_component(_WEB_ID, "proj-web", "folder-web"),
                _drive_component(_ORDERS_ID, "proj-orders", "folder-orders"),
            )
        }
    )
    project_assocs = (
        SourceAssociation(
            project_id=_PROJECT,
            scope=SourceScope("drive", "drive_folder", "folder-web"),
            roles=("frontend",),
            state=AssociationState.CONFIRMED,
            evidence=(),
            created_by="alice",
            version=1,
        ),
        SourceAssociation(
            project_id=_PROJECT,
            scope=SourceScope("drive", "drive_folder", "folder-orders"),
            roles=("api_contract",),
            state=AssociationState.CONFIRMED,
            evidence=(),
            created_by="alice",
            version=1,
        ),
    )
    lookup = LookupArtifacts(
        index,
        catalog,
        project_ids_for=lambda _ref: (_PROJECT,),
    )
    use_case = AssembleProjectContext(
        read_check=lambda *_: True,
        lookup=lookup,
        list_relationships=_RecordingRels(),  # type: ignore[arg-type]
        retrieve=_RecordingRetrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=_ChunkReader(
            texts={web_file: "cancelOrder", orders_file: "cancelOrder"}
        ),
        associations_for=lambda _ref, _project_id: (),
        associations_for_project=lambda _project_id: project_assocs,
        scope_resolvers={
            "google_drive": GoogleDriveSourceScopeResolver(
                identity_store=_Identities()
            )
        },
        max_input_length=100,
        list_project_relationships=project_rels,
        components_for_project=components,
        component_ids_for=live_ids,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=_caller(),
            anchors=(),
            query="cancel order",
            token_budget=10_000,
        )
    )
    match = [
        item
        for item in bundle.component_dependencies
        if item.from_name == "proj-web" and item.to_name == "proj-orders"
    ]
    assert match
    assert calls == ["drive", "drive"]
    assert live_ids.calls == 0


def test_project_scan_does_not_inflate_request_excluded_counts() -> None:
    use_case, project_rels, _components, live_ids, _r, _ret, index = (
        _ac14_world()
    )
    other = SourceReference(
        "github:acme/proj-web/lib/api/other.ts", "github"
    )
    index.upsert(
        _descriptor(
            other,
            "lib/api/other.ts",
            kind=ArtifactKind.CODE_FILE,
            component_ids=(_WEB_ID,),
        )
    )
    live_ids.ids[other] = (_WEB_ID,)
    use_case._catalog.upsert(_catalog_doc(other))
    stale = tuple(
        _relationship(
            relationship_id=f"rel_stale_{index_no:02d}",
            project_id=_PROJECT,
            subject=ArtifactRef(other),
            obj=ArtifactRef(_ORDERS_TS),
            evidence_source=other if index_no < 20 else _PAY_TSX,
            freshness=FRESHNESS_STALE,
        )
        for index_no in range(40)
    )
    unresolved = tuple(
        _relationship(
            relationship_id=f"rel_unresolved_{index_no:02d}",
            project_id=_PROJECT,
            subject=ArtifactRef(_ORDERS_TS),
            obj=UnresolvedKey(f"PAY-{index_no}"),
            evidence_source=_ORDERS_TS,
        )
        for index_no in range(40)
    )
    project_rels.rows = (*project_rels.rows, *stale, *unresolved)
    bundle = use_case.execute(_request_budget(10_000))
    assert bundle.excluded.reasons == {}
    assert bundle.trace.counts["excluded"] == 0
    match = [
        item
        for item in bundle.component_dependencies
        if item.from_name == "proj-web" and item.to_name == "proj-orders"
    ]
    assert match


def test_non_current_or_unsupported_endpoints_omit_verified_dependencies() -> None:
    use_case, *_rest, index = _ac14_world()
    use_case._catalog.upsert(_catalog_doc(_ORDERS_TS, revision="r2"))
    bundle = use_case.execute(_request_budget(10_000))
    assert bundle.component_dependencies == ()

    use_case, *_rest, index = _ac14_world()
    use_case._catalog.upsert(
        _catalog_doc(_ORDERS_TS, status=CatalogStatus.FAILED)
    )
    bundle = use_case.execute(_request_budget(10_000))
    assert bundle.component_dependencies == ()

    use_case, *_rest, index = _ac14_world()
    index.descriptors[_OPENAPI] = replace(
        index.descriptors[_OPENAPI], diagnostic="unsupported"
    )
    bundle = use_case.execute(_request_budget(10_000))
    assert bundle.component_dependencies == ()


def _lab_policy(*, exclude_api_contract: bool) -> ContextSelectionPolicy:
    return ContextSelectionPolicy(
        purpose="lab_deps",
        contexts={
            "business": ContextRoleBudget(("behaviour",)),
            "frontend": ContextRoleBudget(("behaviour", "implementation")),
            "api_contract": ContextRoleBudget(
                () if exclude_api_contract else ("behaviour",)
            ),
        },
    )


def test_purpose_policy_and_contexts_gate_component_dependencies() -> None:
    excluded_policy = _lab_policy(exclude_api_contract=True)
    use_case, *_rest = _ac14_world(
        policies=ContextSelectionPolicyRegistry.from_policies(
            (excluded_policy,)
        )
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=_caller(),
            anchors=("PROJ-123",),
            query="cancel order",
            token_budget=10_000,
            purpose="lab_deps",
        )
    )
    assert (
        bundle.context_status["api_contract"].status
        is ContextOutcome.EXCLUDED_BY_PURPOSE
    )
    assert bundle.component_dependencies == ()

    included_policy = _lab_policy(exclude_api_contract=False)
    use_case, *_rest = _ac14_world(
        policies=ContextSelectionPolicyRegistry.from_policies(
            (included_policy,)
        )
    )
    narrowed = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=_caller(),
            anchors=("PROJ-123",),
            query="cancel order",
            token_budget=10_000,
            purpose="lab_deps",
            contexts=("business",),
        )
    )
    assert narrowed.component_dependencies == ()


def test_many_citations_still_return_dependency_under_default_budget() -> None:
    use_case, project_rels, *_rest = _ac14_world()
    extras = tuple(
        _relationship(
            relationship_id=f"rel_{index:032d}",
            project_id=_PROJECT,
            subject=ArtifactRef(_ORDERS_TS),
            obj=ArtifactRef(_OPENAPI, part_key="cancelOrder"),
            evidence_source=_ORDERS_TS,
        )
        for index in range(600)
    )
    project_rels.rows = (*project_rels.rows, *extras)
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=_caller(),
            anchors=("PROJ-123",),
            query="cancel order",
        )
    )
    match = [
        item
        for item in bundle.component_dependencies
        if item.from_name == "proj-web" and item.to_name == "proj-orders"
    ]
    assert match
    assert len(match[0].relationship_ids) == 8
    assert match[0].relationship_count == 601
    assert bundle.trace.budget_used <= bundle.trace.budget_limit


def test_budget_keeps_later_fitting_dependency_after_a_skip() -> None:
    use_case, project_rels, components, live_ids, _r, _ret, index = (
        _ac14_world()
    )
    long_ref = SourceReference("github:acme/long/file.ts", "github")
    short_from = SourceReference("github:acme/short-from/file.ts", "github")
    short_to = SourceReference("github:acme/short-to/file.ts", "github")
    long_id = "cmp_long"
    short_from_id = "cmp_short_from"
    short_to_id = "cmp_short_to"
    index.upsert(
        _descriptor(
            long_ref,
            "file.ts",
            kind=ArtifactKind.CODE_FILE,
            component_ids=(long_id,),
        )
    )
    index.upsert(
        _descriptor(
            short_from,
            "file.ts",
            kind=ArtifactKind.CODE_FILE,
            component_ids=(short_from_id,),
        )
    )
    index.upsert(
        _descriptor(
            short_to,
            "file.ts",
            kind=ArtifactKind.CODE_FILE,
            component_ids=(short_to_id,),
        )
    )
    live_ids.ids[long_ref] = (long_id,)
    live_ids.ids[short_from] = (short_from_id,)
    live_ids.ids[short_to] = (short_to_id,)
    for reference in (long_ref, short_from, short_to):
        use_case._catalog.upsert(_catalog_doc(reference))
    components.by_project[_PROJECT] = (
        *components.by_project[_PROJECT],
        _component(
            long_id,
            _PROJECT,
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "acme/long",
        ),
        _component(short_from_id, _PROJECT, "y", "acme/short-from"),
        _component(short_to_id, _PROJECT, "z", "acme/short-to"),
    )
    long_edge = _relationship(
        relationship_id="rel_long_pair",
        project_id=_PROJECT,
        subject=ArtifactRef(long_ref),
        obj=ArtifactRef(short_to),
        evidence_source=long_ref,
    )
    short_edge = _relationship(
        relationship_id="rel_short_pair",
        project_id=_PROJECT,
        subject=ArtifactRef(short_from),
        obj=ArtifactRef(short_to),
        evidence_source=short_from,
    )
    project_rels.rows = tuple(
        row for row in project_rels.rows if row.project_id != _PROJECT
    )
    evidence_only = use_case.execute(_request_budget(10_000))
    long_cost = CharacterTokenCounter().count(
        "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa->z verified rel_long_pair"
    )
    short_cost = CharacterTokenCounter().count("y->z verified rel_short_pair")
    assert long_cost > short_cost
    project_rels.rows = (*project_rels.rows, long_edge, short_edge)
    tight_budget = evidence_only.trace.budget_used + short_cost
    bundle = use_case.execute(_request_budget(tight_budget))
    names = {
        (item.from_name, item.to_name) for item in bundle.component_dependencies
    }
    assert ("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "z") not in names
    assert ("y", "z") in names
    assert "component_dependencies" in bundle.trace.truncated_sections
    assert bundle.trace.budget_used <= bundle.trace.budget_limit
