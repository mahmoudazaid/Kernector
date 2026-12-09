"""ListArtifactRelationships project scope and inverse display (#374)."""

from __future__ import annotations

from pathlib import Path

import pytest

from application.relationship.list import ListArtifactRelationships
from application.relationship.reconcile import ReconcileProjectRelationships
from domain.artifact.kinds import ArtifactKind
from domain.artifact.models import ArtifactDescriptor, ArtifactRef, ContextAssignment
from domain.knowledge import SourceReference, SourceType
from domain.project.errors import ProjectNotFoundError
from domain.relationship.errors import ArtifactNotVisibleError
from domain.relationship.models import (
    ORIGIN_PROVIDER_DECLARED,
    VERIFICATION_VERIFIED,
    EvidenceRef,
)
from infrastructure.artifact.sql_index import SqlArtifactIndex
from infrastructure.relationship.sql_store import SqlRelationshipStore


def _descriptor(source_id: str, key: str) -> ArtifactDescriptor:
    return ArtifactDescriptor(
        reference=SourceReference(source_id, SourceType.JIRA),
        revision="r1",
        kind=ArtifactKind.STORY,
        contexts=(ContextAssignment("business", "role_default"),),
        external_keys=(key,),
        title=key,
    )


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "catalog.sqlite"


@pytest.fixture
def index(path: Path) -> SqlArtifactIndex:
    return SqlArtifactIndex(path, "ws-a")


@pytest.fixture
def store(path: Path) -> SqlRelationshipStore:
    return SqlRelationshipStore(path, "ws-a")


def test_lists_inverse_relation_from_object_side(
    index: SqlArtifactIndex, store: SqlRelationshipStore
) -> None:
    index.upsert(_descriptor("inst/PROJ:PROJ-140", "PROJ-140"))
    index.upsert(_descriptor("inst/PROJ:PROJ-123", "PROJ-123"))
    store.upsert_from_evidence(
        project_id="prj_orders",
        subject=ArtifactRef(SourceReference("inst/PROJ:PROJ-140", "jira")),
        relation_type="tests",
        object=ArtifactRef(SourceReference("inst/PROJ:PROJ-123", "jira")),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=EvidenceRef(
            source=SourceReference("inst/PROJ:PROJ-140", "jira"),
            revision="r1",
            locator="field=issuelinks;type=Tests;dir=out;key=PROJ-123",
            extractor_id="jira_explicit_links",
        ),
        seen_at="2026-10-01T12:00:00Z",
    )
    use_case = ListArtifactRelationships(
        store,
        index,
        project_exists=lambda project_id: project_id == "prj_orders",
        project_ids_for=lambda _ref: ("prj_orders",),
        inverse_names={"tests": "tested_by"},
    )

    views = use_case.execute("prj_orders", "PROJ-123")

    assert len(views) == 1
    assert views[0].relation_type == "tested_by"
    assert views[0].direction == "inward"
    assert views[0].origin == ORIGIN_PROVIDER_DECLARED
    assert views[0].subject.contexts == ("business",)


def test_drops_edges_when_evidence_source_no_longer_associated(
    index: SqlArtifactIndex, store: SqlRelationshipStore
) -> None:
    index.upsert(_descriptor("inst/OPS:OPS-9", "OPS-9"))
    index.upsert(_descriptor("inst/PROJ:PROJ-123", "PROJ-123"))
    store.upsert_from_evidence(
        project_id="prj_orders",
        subject=ArtifactRef(SourceReference("inst/OPS:OPS-9", "jira")),
        relation_type="blocks",
        object=ArtifactRef(SourceReference("inst/PROJ:PROJ-123", "jira")),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=EvidenceRef(
            source=SourceReference("inst/OPS:OPS-9", "jira"),
            revision="r1",
            locator="field=issuelinks;type=Blocks;dir=out;key=PROJ-123",
            extractor_id="jira_explicit_links",
        ),
        seen_at="2026-10-01T12:00:00Z",
    )
    associations = {
        "inst/OPS:OPS-9": (),
        "inst/PROJ:PROJ-123": ("prj_orders",),
    }
    use_case = ListArtifactRelationships(
        store,
        index,
        project_exists=lambda project_id: project_id == "prj_orders",
        project_ids_for=lambda ref: associations.get(ref.source_id, ()),
        inverse_names={"blocks": "blocked_by"},
    )

    assert use_case.execute("prj_orders", "PROJ-123") == ()


def test_hides_edges_after_association_removed_marks_stale(
    index: SqlArtifactIndex, store: SqlRelationshipStore
) -> None:
    """Association remove marks stale, but project reads must still drop the edge."""
    ops = SourceReference("inst/OPS:OPS-9", "jira")
    index.upsert(_descriptor("inst/OPS:OPS-9", "OPS-9"))
    index.upsert(_descriptor("inst/PROJ:PROJ-123", "PROJ-123"))
    edge = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=ArtifactRef(ops),
        relation_type="blocks",
        object=ArtifactRef(SourceReference("inst/PROJ:PROJ-123", "jira")),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=EvidenceRef(
            source=ops,
            revision="r1",
            locator="field=issuelinks;type=Blocks;dir=out;key=PROJ-123",
            extractor_id="jira_explicit_links",
        ),
        seen_at="2026-10-01T12:00:00Z",
    )
    ReconcileProjectRelationships(store).on_association_removed(
        "prj_orders",
        (ops,),
        scope_token="jira/OPS",
    )
    assert store.get(edge.relationship_id).freshness == "stale"

    associations = {
        "inst/OPS:OPS-9": (),
        "inst/PROJ:PROJ-123": ("prj_orders",),
    }
    use_case = ListArtifactRelationships(
        store,
        index,
        project_exists=lambda project_id: project_id == "prj_orders",
        project_ids_for=lambda ref: associations.get(ref.source_id, ()),
        inverse_names={"blocks": "blocked_by"},
    )

    assert use_case.execute("prj_orders", "PROJ-123") == ()


def test_lists_stale_orphan_when_placeholder_source_still_associated(
    index: SqlArtifactIndex, store: SqlRelationshipStore
) -> None:
    """Provider orphan placeholders stay listed while the source remains associated."""
    source = SourceReference("inst/PROJ:PROJ-140", "jira")
    index.upsert(_descriptor("inst/PROJ:PROJ-140", "PROJ-140"))
    index.upsert(_descriptor("inst/PROJ:PROJ-456", "PROJ-456"))
    orphan = store.upsert_from_evidence(
        project_id="prj_orders",
        subject=ArtifactRef(source),
        relation_type="tests",
        object=ArtifactRef(SourceReference("inst/PROJ:PROJ-456", "jira")),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=EvidenceRef(
            source=source,
            revision="r1",
            locator="link=orphan",
            extractor_id="jira_explicit_links",
        ),
        seen_at="2026-10-01T12:00:00Z",
    )
    store.invalidate_provider_orphans(
        source=source,
        revision="r1",
        keep_relationship_ids=frozenset(),
    )
    assert store.get(orphan.relationship_id).freshness == "stale"

    use_case = ListArtifactRelationships(
        store,
        index,
        project_exists=lambda project_id: project_id == "prj_orders",
        project_ids_for=lambda _ref: ("prj_orders",),
        inverse_names={"tests": "tested_by"},
    )

    views = use_case.execute("prj_orders", "PROJ-140")
    assert len(views) == 1
    assert views[0].relationship_id == orphan.relationship_id
    assert views[0].freshness == "stale"
    assert views[0].evidence == ()


def test_lists_part_and_whole_edges_with_direction(
    index: SqlArtifactIndex, store: SqlRelationshipStore
) -> None:
    from domain.artifact.models import ArtifactPart
    from domain.relationship.models import UnresolvedKey

    index.upsert(
        ArtifactDescriptor(
            reference=SourceReference("inst/api:openapi.yaml", SourceType.GITHUB),
            revision="r1",
            kind=ArtifactKind.API_SPEC,
            contexts=(ContextAssignment("operations", "role_default"),),
            external_keys=("openapi", "GET /orders", "listOrders"),
            title="openapi",
            parts=(
                ArtifactPart(
                    kind="operation",
                    part_key="GET /orders",
                    operation_id="listOrders",
                ),
            ),
        )
    )
    index.upsert(_descriptor("inst/PROJ:PROJ-140", "PROJ-140"))
    store.upsert_from_evidence(
        project_id="prj_orders",
        subject=ArtifactRef(SourceReference("inst/PROJ:PROJ-140", "jira")),
        relation_type="tests",
        object=ArtifactRef(
            SourceReference("inst/api:openapi.yaml", "github"),
            part_key="GET /orders",
        ),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=EvidenceRef(
            source=SourceReference("inst/PROJ:PROJ-140", "jira"),
            revision="r1",
            locator="field=issuelinks;type=Tests;dir=out;key=openapi",
            extractor_id="jira_explicit_links",
        ),
        seen_at="2026-10-01T12:00:00Z",
    )
    store.upsert_from_evidence(
        project_id="prj_orders",
        subject=ArtifactRef(SourceReference("inst/PROJ:PROJ-140", "jira")),
        relation_type="tests",
        object=ArtifactRef(SourceReference("inst/api:openapi.yaml", "github")),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=EvidenceRef(
            source=SourceReference("inst/PROJ:PROJ-140", "jira"),
            revision="r1",
            locator="field=issuelinks;type=Tests;dir=out;key=openapi#whole",
            extractor_id="jira_explicit_links",
        ),
        seen_at="2026-10-01T12:00:00Z",
    )
    store.upsert_from_evidence(
        project_id="prj_orders",
        subject=ArtifactRef(SourceReference("inst/api:openapi.yaml", "github")),
        relation_type="relates_to",
        object=UnresolvedKey("DOC-1"),
        origin=ORIGIN_PROVIDER_DECLARED,
        verification=VERIFICATION_VERIFIED,
        confidence=1.0,
        freshness="current",
        evidence=EvidenceRef(
            source=SourceReference("inst/api:openapi.yaml", "github"),
            revision="r1",
            locator="field=issuelinks;type=Relates;dir=out;key=DOC-1",
            extractor_id="jira_explicit_links",
        ),
        seen_at="2026-10-01T12:00:00Z",
    )
    use_case = ListArtifactRelationships(
        store,
        index,
        project_exists=lambda project_id: project_id == "prj_orders",
        project_ids_for=lambda _ref: ("prj_orders",),
        inverse_names={"tests": "tested_by", "relates_to": "relates_to"},
    )

    by_part_key = use_case.execute("prj_orders", "GET /orders")
    by_operation_id = use_case.execute("prj_orders", "listOrders")
    assert {
        (view.relation_type, view.direction, view.object.part_key)
        for view in by_part_key
    } == {
        ("tested_by", "inward", "GET /orders"),
        ("tested_by", "inward", None),
        ("relates_to", "outward", None),
    }
    assert {
        (view.relation_type, view.direction, view.object.part_key)
        for view in by_operation_id
    } == {
        (view.relation_type, view.direction, view.object.part_key)
        for view in by_part_key
    }


def test_rejects_unknown_project_and_invisible_key(
    index: SqlArtifactIndex, store: SqlRelationshipStore
) -> None:
    index.upsert(_descriptor("inst/PROJ:PROJ-123", "PROJ-123"))
    use_case = ListArtifactRelationships(
        store,
        index,
        project_exists=lambda project_id: project_id == "prj_orders",
        project_ids_for=lambda _ref: (),
    )

    with pytest.raises(ProjectNotFoundError):
        use_case.execute("prj_missing", "PROJ-123")
    with pytest.raises(ArtifactNotVisibleError):
        use_case.execute("prj_orders", "PROJ-123")


def test_verified_current_filter_excludes_stale_and_flagged(
    index: SqlArtifactIndex, store: SqlRelationshipStore
) -> None:
    index.upsert(_descriptor("inst/PROJ:PROJ-140", "PROJ-140"))
    index.upsert(_descriptor("inst/PROJ:PROJ-123", "PROJ-123"))
    index.upsert(_descriptor("inst/PROJ:PROJ-456", "PROJ-456"))
    index.upsert(_descriptor("inst/PROJ:PROJ-789", "PROJ-789"))
    source = SourceReference("inst/PROJ:PROJ-140", "jira")

    def _edge(object_id: str, locator: str):
        return store.upsert_from_evidence(
            project_id="prj_orders",
            subject=ArtifactRef(source),
            relation_type="tests",
            object=ArtifactRef(SourceReference(object_id, "jira")),
            origin=ORIGIN_PROVIDER_DECLARED,
            verification=VERIFICATION_VERIFIED,
            confidence=1.0,
            freshness="current",
            evidence=EvidenceRef(
                source=source,
                revision="r1",
                locator=locator,
                extractor_id="jira_explicit_links",
            ),
            seen_at="2026-10-01T12:00:00Z",
        )

    current = _edge("inst/PROJ:PROJ-123", "link=current")
    stale = _edge("inst/PROJ:PROJ-456", "link=stale")
    flagged = _edge("inst/PROJ:PROJ-789", "link=flagged")
    store.invalidate_provider_orphans(
        source=source,
        revision="r1",
        keep_relationship_ids=frozenset({current.relationship_id}),
        human_confirmed_ids=frozenset({flagged.relationship_id}),
    )

    use_case = ListArtifactRelationships(
        store,
        index,
        project_exists=lambda project_id: project_id == "prj_orders",
        project_ids_for=lambda _ref: ("prj_orders",),
        inverse_names={"tests": "tested_by"},
    )

    default_views = use_case.execute("prj_orders", "PROJ-140")
    assert {view.relationship_id for view in default_views} == {
        current.relationship_id,
        stale.relationship_id,
        flagged.relationship_id,
    }
    by_id = {view.relationship_id: view for view in default_views}
    assert by_id[current.relationship_id].freshness == "current"
    assert by_id[stale.relationship_id].freshness == "stale"
    assert by_id[flagged.relationship_id].needs_reconfirmation is True

    verified = use_case.execute(
        "prj_orders", "PROJ-140", filters={"verified_current": "true"}
    )
    assert [view.relationship_id for view in verified] == [current.relationship_id]
    assert verified[0].needs_reconfirmation is False
    assert verified[0].freshness == "current"
