"""AC1 gold fixture assertion for AssembleProjectContext (#673)."""

from __future__ import annotations

from datetime import UTC, datetime

import yaml

from application.artifact.lookup import LookupArtifacts
from application.contracts import RetrieveResponse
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
from domain.project.models import (
    AssociationState,
    SourceAssociation,
    SourceScope,
)
from domain.relationship.models import FRESHNESS_CURRENT, VERIFICATION_VERIFIED
from infrastructure.project.token_counter import CharacterTokenCounter
from test.document_doubles import InMemoryDocumentCatalog
from test.fixtures.project_intelligence.loader import fixture_path

_NOW = datetime(2026, 10, 1, tzinfo=UTC)


def _catalog(reference: SourceReference, revision: str = "r1") -> CatalogDocument:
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


def _desc(
    source_id: str,
    key: str,
    *,
    source_type: str,
    kind: ArtifactKind,
    title: str,
) -> ArtifactDescriptor:
    return ArtifactDescriptor(
        reference=SourceReference(source_id, source_type),
        revision="r1",
        kind=kind,
        contexts=(ContextAssignment("business", "role_default"),),
        external_keys=(key,),
        title=title,
    )


class _Index:
    def __init__(self, *items: ArtifactDescriptor) -> None:
        self._items = {item.reference: item for item in items}
        self._by_key: dict[str, ArtifactDescriptor] = {}
        for item in items:
            for key in item.external_keys:
                self._by_key[key] = item

    def upsert(self, descriptor: ArtifactDescriptor) -> None: ...
    def remove(self, reference: SourceReference) -> None: ...
    def get(self, reference: SourceReference) -> ArtifactDescriptor | None:
        return self._items.get(reference)

    def find_by_key(self, keys: tuple[str, ...]) -> tuple[ArtifactDescriptor, ...]:
        return tuple(
            self._by_key[key] for key in keys if key in self._by_key
        )

    def list_for_scope(
        self, *, source_type: str | None = None
    ) -> tuple[ArtifactDescriptor, ...]:
        return tuple(self._items.values())


class _Chunks:
    def __init__(self, texts: dict[SourceReference, str]) -> None:
        self._texts = texts

    def list_source_chunks(
        self, reference: SourceReference, *, limit: int | None = None, offset: int = 0
    ) -> ChunkPage:
        del offset
        text = self._texts.get(reference, "")
        if not text or limit == 0:
            return ChunkPage(chunks=(), has_more=False)
        chunk = DocumentChunk(
            metadata=SourceMetadata(reference, title=reference.source_id),
            index=0,
            content=text,
        )
        return ChunkPage(chunks=(chunk,), has_more=False)


class _Rels:
    def __init__(self, views: tuple[RelationshipView, ...]) -> None:
        self._views = views

    def execute(self, project_id, key, *, filters=None):  # type: ignore[no-untyped-def]
        del project_id, filters
        if key != "PROJ-123":
            return ()
        return self._views


class _Retrieve:
    def execute(self, request):  # type: ignore[no-untyped-def]
        del request
        return RetrieveResponse(hits=())


def _endpoint(source_id: str, key: str, source_type: str) -> RelationshipEndpointView:
    return RelationshipEndpointView(
        kind="artifact",
        key=key,
        source_type=source_type,
        source_id=source_id,
        part_key=None,
        contexts=("business",),
    )


def _related(
    *,
    relationship_id: str,
    relation_type: str,
    source_id: str,
    key: str,
    source_type: str,
    direction: str = "outward",
) -> RelationshipView:
    subject = _endpoint("jira:PROJ-123", "PROJ-123", "jira")
    neighbour = _endpoint(source_id, key, source_type)
    if direction == "inward":
        subject, neighbour = neighbour, subject
    return RelationshipView(
        relationship_id=relationship_id,
        project_id="prj_proj",
        relation_type=relation_type,
        direction=direction,
        subject=subject,
        object=neighbour,
        origin="provider_declared",
        verification=VERIFICATION_VERIFIED,
        freshness=FRESHNESS_CURRENT,
        confidence=1.0,
        evidence=(
            RelationshipEvidenceView(
                source_type=source_type,
                source_id=source_id,
                revision="r1",
                locator="fixture",
                extractor_id="fixture",
            ),
        ),
        decision_actor=None,
        decision_at=None,
        canonical_relation_type=relation_type,
    )


def test_ac1_bundle_matches_gold_context_proj_123() -> None:
    gold = yaml.safe_load(fixture_path("gold", "context_PROJ-123.yaml").read_text())
    story = _desc(
        "jira:PROJ-123",
        "PROJ-123",
        source_type="jira",
        kind=ArtifactKind.STORY,
        title="Cancel an order",
    )
    docs = _desc(
        "github:acme/proj-orders:docs/orders.md",
        "docs/orders.md",
        source_type="github",
        kind=ArtifactKind.DOCUMENT,
        title="orders.md",
    )
    test_issue = _desc(
        "jira:PROJ-140",
        "PROJ-140",
        source_type="jira",
        kind=ArtifactKind.TEST_CASE,
        title="Cancel order test",
    )
    robot = _desc(
        "github:acme/proj-tests:tests/orders/cancel_order.robot",
        "cancel_order.robot",
        source_type="github",
        kind=ArtifactKind.AUTOMATED_TEST,
        title="cancel_order.robot",
    )
    related = _desc(
        "jira:PROJ-130",
        "PROJ-130",
        source_type="jira",
        kind=ArtifactKind.STORY,
        title="Related",
    )
    code = _desc(
        "github:acme/proj-orders:orders/cancel.py",
        "orders/cancel.py",
        source_type="github",
        kind=ArtifactKind.CODE_FILE,
        title="cancel.py",
    )
    pay = _desc(
        "jira:PAY-123",
        "PAY-123",
        source_type="jira",
        kind=ArtifactKind.STORY,
        title="PAY decoy",
    )
    index = _Index(story, docs, test_issue, robot, related, code, pay)
    catalog = InMemoryDocumentCatalog()
    texts: dict[SourceReference, str] = {}
    for item in (story, docs, test_issue, robot, related, code, pay):
        catalog.upsert(_catalog(item.reference))
        texts[item.reference] = item.title or item.reference.source_id
    # Seed file bodies from fixtures where present.
    texts[docs.reference] = fixture_path(
        "acme", "proj-orders", "docs", "orders.md"
    ).read_text(encoding="utf-8")
    texts[code.reference] = fixture_path(
        "acme", "proj-orders", "orders", "cancel.py"
    ).read_text(encoding="utf-8")
    texts[robot.reference] = fixture_path(
        "acme", "proj-tests", "tests", "orders", "cancel_order.robot"
    ).read_text(encoding="utf-8")

    views = (
        _related(
            relationship_id="r-docs",
            relation_type="references",
            source_id=docs.reference.source_id,
            key="docs/orders.md",
            source_type="github",
        ),
        _related(
            relationship_id="r-140",
            relation_type="tested_by",
            source_id=test_issue.reference.source_id,
            key="PROJ-140",
            source_type="jira",
            direction="inward",
        ),
        _related(
            relationship_id="r-robot",
            relation_type="tested_by",
            source_id=robot.reference.source_id,
            key="cancel_order.robot",
            source_type="github",
        ),
        _related(
            relationship_id="r-130",
            relation_type="relates_to",
            source_id=related.reference.source_id,
            key="PROJ-130",
            source_type="jira",
        ),
        _related(
            relationship_id="r-code",
            relation_type="references",
            source_id=code.reference.source_id,
            key="orders/cancel.py",
            source_type="github",
        ),
        # Decoy edge that must not appear: neighbour outside project.
        _related(
            relationship_id="r-pay",
            relation_type="relates_to",
            source_id=pay.reference.source_id,
            key="PAY-123",
            source_type="jira",
        ),
    )

    proj_ids = {
        story.reference: ("prj_proj",),
        docs.reference: ("prj_proj",),
        test_issue.reference: ("prj_proj",),
        robot.reference: ("prj_proj",),
        related.reference: ("prj_proj",),
        code.reference: ("prj_proj",),
        pay.reference: ("prj_pay",),
    }
    lookup = LookupArtifacts(
        index,
        catalog,
        project_ids_for=lambda ref: proj_ids.get(ref, ()),
    )
    use_case = AssembleProjectContext(
        read_check=lambda *_: True,
        lookup=lookup,
        list_relationships=_Rels(views),  # type: ignore[arg-type]
        retrieve=_Retrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=_Chunks(texts),
        associations_for=lambda ref, _pid: (
            (
                SourceAssociation(
                    project_id="prj_proj",
                    scope=SourceScope(
                        connector_id="c1",
                        scope_kind="project_key",
                        scope_value="PROJ",
                    ),
                    roles=("business",),
                    state=AssociationState.CONFIRMED,
                    evidence=(),
                    created_by="alice",
                    version=1,
                ),
            )
            if ref in proj_ids and "prj_proj" in proj_ids[ref]
            else ()
        ),
        max_input_length=10_000,
    )

    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id="prj_proj",
            caller=ProjectAccessCaller(
                principal=Principal(user_id="usr_1", username="alice"),
                workspace_id="ws-a",
            ),
            anchors=("PROJ-123",),
            token_budget=50_000,
        )
    )

    assert [item.source_id for item in bundle.anchors] == ["jira:PROJ-123"]
    related_keys = {
        item.source_id.split(":")[-1]
        if item.source_type == "jira"
        else item.source_id.split(":")[-1]
        for item in bundle.verified_related
    }
    # Normalize to gold keys.
    related_keys = set()
    for item in bundle.verified_related:
        for key in (
            "docs/orders.md",
            "PROJ-140",
            "cancel_order.robot",
            "PROJ-130",
            "orders/cancel.py",
            "PAY-123",
        ):
            if key in item.source_id or key == item.relation_type:
                pass
        if "orders.md" in item.source_id:
            related_keys.add("docs/orders.md")
        elif "PROJ-140" in item.source_id:
            related_keys.add("PROJ-140")
        elif "cancel_order.robot" in item.source_id:
            related_keys.add("cancel_order.robot")
        elif "PROJ-130" in item.source_id:
            related_keys.add("PROJ-130")
        elif "cancel.py" in item.source_id:
            related_keys.add("orders/cancel.py")
        elif "PAY-123" in item.source_id:
            related_keys.add("PAY-123")

    expected = {entry["key"] for entry in gold["verified_related"]}
    assert related_keys == expected
    assert "PAY-123" not in related_keys
    assert all(item.untrusted for item in bundle.anchors)
    assert all(item.untrusted for item in bundle.verified_related)
