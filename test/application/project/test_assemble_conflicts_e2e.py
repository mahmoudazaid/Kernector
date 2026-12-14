"""End-to-end structural conflicts through AssembleProjectContext (#675 reviews)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from application.artifact.lookup import LookupArtifacts
from application.contracts import RetrieveResponse
from application.project.assemble_context import (
    AssembleProjectContext,
    AssembleProjectContextRequest,
)
from application.relationship.list import ListArtifactRelationships
from application.relationship.match import MatchProjectReferences
from domain.artifact.kinds import ArtifactKind
from domain.artifact.models import ArtifactDescriptor, ArtifactPart, ContextAssignment
from domain.auth.principal import Principal
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ChunkPage,
    DocumentChunk,
    SourceDocument,
    SourceMetadata,
    SourceReference,
)
from domain.project.access import ProjectAccessCaller
from domain.project.conflicts import (
    KIND_UNRESOLVED_REFERENCE,
)
from domain.project.context_outcomes import ContextOutcome
from domain.project.models import (
    AssociationState,
    SourceAssociation,
    SourceScope,
)
from domain.relationship.matching import MatchLimits
from infrastructure.artifact.openapi import extract_openapi_parts
from infrastructure.artifact.sql_index import SqlArtifactIndex
from infrastructure.project.token_counter import CharacterTokenCounter
from infrastructure.relationship.sql_store import SqlRelationshipStore
from packs.software_delivery.project.contexts import SOFTWARE_DELIVERY_CONTEXTS
from packs.software_delivery.relationship.matchers.api_operation import (
    ApiOperationMentionMatcher,
)
from packs.software_delivery.relationship.types import (
    CONTEXT_RELATIONS,
    RELATION_INVERSE_NAMES,
)
from test.document_doubles import InMemoryDocumentCatalog
from test.fixtures.project_intelligence.loader import fixture_path, read_text

_NOW = datetime(2026, 10, 1, tzinfo=UTC)
_PROJECT = "prj_proj"
_LIMITS = MatchLimits(
    max_content_bytes=1_048_576,
    max_mentions=100,
    max_catalogue_entries=10_000,
    max_compiled_pattern_size=65_536,
)


class _Vocab:
    contexts = SOFTWARE_DELIVERY_CONTEXTS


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


class _Retrieve:
    def execute(self, request):  # type: ignore[no-untyped-def]
        del request
        return RetrieveResponse(hits=())


def _catalog(reference: SourceReference) -> CatalogDocument:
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
        revision="r1",
        connector_id="c1",
    )


def _assoc(*roles: str, connector: str = "jira", value: str = "PROJ") -> SourceAssociation:
    return SourceAssociation(
        project_id=_PROJECT,
        scope=SourceScope(connector, "project", value),
        state=AssociationState.CONFIRMED,
        roles=roles,
        evidence=(),
        created_by="alice",
        version=1,
    )


def _caller() -> ProjectAccessCaller:
    return ProjectAccessCaller(
        principal=Principal(user_id="usr_1", username="alice"),
        workspace_id="ws-a",
    )


def test_unresolved_reference_from_persisted_unresolved_key(tmp_path: Path) -> None:
    """Missing operation mention becomes UnresolvedKey edge → conflict on assemble."""
    db = tmp_path / "catalog.sqlite"
    index = SqlArtifactIndex(db, "ws-a")
    store = SqlRelationshipStore(db, "ws-a")
    catalog = InMemoryDocumentCatalog()

    openapi_text = (
        "openapi: 3.0.3\n"
        "info: {title: Orders, version: '1.0'}\n"
        "paths:\n"
        "  /orders/{id}/cancel:\n"
        "    post:\n"
        "      operationId: cancelOrder\n"
        "      responses: {'200': {description: ok}}\n"
    )
    api_ref = SourceReference("github:acme/proj-orders:api/openapi.yaml", "github")
    api_doc = SourceDocument(
        SourceMetadata(
            reference=api_ref,
            title="openapi.yaml",
            provider="github",
            content_format="yaml",
            extra={
                "github_owner": "acme",
                "github_repo": "proj-orders",
                "github_path": "api/openapi.yaml",
                "github_blob_sha": "r1",
                "file_name": "openapi.yaml",
            },
        ),
        openapi_text,
    )
    extracted = extract_openapi_parts(api_doc)
    assert extracted.diagnostic is None
    assert any(part.operation_id == "cancelOrder" for part in extracted.parts)
    api = ArtifactDescriptor(
        reference=api_ref,
        revision="r1",
        kind=ArtifactKind.API_SPEC,
        contexts=(
            ContextAssignment("api_contract", "path_rule"),
            ContextAssignment("backend", "role_default"),
        ),
        external_keys=extracted.external_keys,
        parts=extracted.parts,
        title="openapi.yaml",
    )
    story_ref = SourceReference("jira:PROJ-123", "jira")
    story = ArtifactDescriptor(
        reference=story_ref,
        revision="r1",
        kind=ArtifactKind.STORY,
        contexts=(ContextAssignment("business", "role_default"),),
        external_keys=("PROJ-123",),
        title="Cancel an order",
    )
    story_text = (
        "As a shopper I can cancelOrder and also POST /orders/{id}/refund "
        "via refundOrder when needed."
    )
    index.upsert(api)
    index.upsert(story)
    catalog.upsert(_catalog(api_ref))
    catalog.upsert(_catalog(story_ref))
    texts = {story_ref: story_text, api_ref: openapi_text}

    github_assoc = SourceAssociation(
        project_id=_PROJECT,
        scope=SourceScope("github", "repo", "acme/proj-orders"),
        state=AssociationState.CONFIRMED,
        roles=("backend",),
        evidence=(),
        created_by="alice",
        version=1,
    )
    associations = (_assoc("business"), github_assoc)

    def project_ids_for(reference: SourceReference) -> tuple[str, ...]:
        return (_PROJECT,)

    def associations_for(reference: SourceReference, project_id: str) -> tuple:
        del project_id
        if reference.source_type == "jira":
            return (_assoc("business"),)
        return (github_assoc,)

    match = MatchProjectReferences(
        store,
        index,
        catalog,
        project_ids_for=project_ids_for,
        matchers=(ApiOperationMentionMatcher(),),
        limits=_LIMITS,
        rule_catalogue_version="software_delivery.matchers.v1",
        context_relations=CONTEXT_RELATIONS,
        now=lambda: "2026-10-01T12:00:00Z",
    )
    match.execute(
        SourceDocument(
            SourceMetadata(
                reference=story_ref,
                title="PROJ-123",
                provider="jira",
                content_format="text",
            ),
            story_text,
        ),
        revision="r1",
    )

    use_case = AssembleProjectContext(
        read_check=lambda _c, _p: True,
        lookup=LookupArtifacts(
            index, catalog, project_ids_for=project_ids_for
        ),
        list_relationships=ListArtifactRelationships(
            store,
            index,
            project_exists=lambda _p: True,
            project_ids_for=project_ids_for,
            inverse_names=RELATION_INVERSE_NAMES,
        ),
        retrieve=_Retrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=_Chunks(texts),
        associations_for=associations_for,
        associations_for_project=lambda _p: associations,
        vocabulary=_Vocab(),
        max_input_length=10_000,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=_caller(),
            anchors=("PROJ-123",),
        )
    )
    unresolved = [
        conflict
        for conflict in bundle.conflicts
        if conflict.kind == KIND_UNRESOLVED_REFERENCE
    ]
    assert unresolved, bundle.conflicts
    claim_locators = {
        side.locator
        for conflict in unresolved
        for side in conflict.sides
        if side.locator.startswith("reference:")
    }
    assert any(
        "refund" in locator.lower() or "POST" in locator for locator in claim_locators
    )


def test_unsupported_malformed_spec_via_list_for_scope(tmp_path: Path) -> None:
    """Malformed OpenAPI not reachable via anchors still yields unsupported."""
    db = tmp_path / "catalog.sqlite"
    index = SqlArtifactIndex(db, "ws-a")
    store = SqlRelationshipStore(db, "ws-a")
    catalog = InMemoryDocumentCatalog()

    broken_text = read_text("api/broken.yaml")
    broken_ref = SourceReference("github:acme/proj-api:openapi.yaml", "github")
    broken_doc = SourceDocument(
        SourceMetadata(
            reference=broken_ref,
            title="openapi.yaml",
            provider="github",
            content_format="yaml",
            extra={
                "github_owner": "acme",
                "github_repo": "proj-api",
                "github_path": "openapi.yaml",
                "github_blob_sha": "r1",
                "file_name": "openapi.yaml",
            },
        ),
        broken_text,
    )
    extracted = extract_openapi_parts(broken_doc)
    assert extracted.diagnostic == "unsupported"
    broken = ArtifactDescriptor(
        reference=broken_ref,
        revision="r1",
        kind=ArtifactKind.API_SPEC,
        contexts=(ContextAssignment("api_contract", "path_rule"),),
        external_keys=(),
        parts=(),
        title="openapi.yaml",
        diagnostic="unsupported",
    )
    story_ref = SourceReference("jira:PROJ-123", "jira")
    story = ArtifactDescriptor(
        reference=story_ref,
        revision="r1",
        kind=ArtifactKind.STORY,
        contexts=(ContextAssignment("business", "role_default"),),
        external_keys=("PROJ-123",),
        title="Story",
    )
    index.upsert(broken)
    index.upsert(story)
    catalog.upsert(_catalog(broken_ref))
    catalog.upsert(_catalog(story_ref))

    github_assoc = SourceAssociation(
        project_id=_PROJECT,
        scope=SourceScope("github", "repo", "acme/proj-api"),
        state=AssociationState.CONFIRMED,
        roles=("api_contract",),
        evidence=(),
        created_by="alice",
        version=1,
    )
    associations = (_assoc("business"), github_assoc)

    def project_ids_for(reference: SourceReference) -> tuple[str, ...]:
        return (_PROJECT,)

    def associations_for(reference: SourceReference, project_id: str) -> tuple:
        del project_id
        if reference.source_type == "jira":
            return (_assoc("business"),)
        return (github_assoc,)

    use_case = AssembleProjectContext(
        read_check=lambda _c, _p: True,
        lookup=LookupArtifacts(
            index, catalog, project_ids_for=project_ids_for
        ),
        list_relationships=ListArtifactRelationships(
            store,
            index,
            project_exists=lambda _p: True,
            project_ids_for=project_ids_for,
            inverse_names=RELATION_INVERSE_NAMES,
        ),
        retrieve=_Retrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=_Chunks({story_ref: "Story", broken_ref: broken_text}),
        associations_for=associations_for,
        associations_for_project=lambda _p: associations,
        vocabulary=_Vocab(),
        max_input_length=10_000,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=_caller(),
            anchors=("PROJ-123",),
        )
    )
    assert bundle.context_status["api_contract"].status is ContextOutcome.UNSUPPORTED
    assert bundle.context_status["business"].status is ContextOutcome.AVAILABLE


def test_classification_provides_context_without_role(tmp_path: Path) -> None:
    """openapi classified into api_contract is associated even if role is backend."""
    db = tmp_path / "catalog.sqlite"
    index = SqlArtifactIndex(db, "ws-a")
    store = SqlRelationshipStore(db, "ws-a")
    catalog = InMemoryDocumentCatalog()

    api_ref = SourceReference("github:acme/proj-orders:api/openapi.yaml", "github")
    api = ArtifactDescriptor(
        reference=api_ref,
        revision="r1",
        kind=ArtifactKind.API_SPEC,
        contexts=(
            ContextAssignment("api_contract", "openapi_to_api_contract"),
            ContextAssignment("backend", "role_default"),
        ),
        external_keys=("cancelOrder",),
        parts=(
            ArtifactPart(
                kind="operation",
                part_key="POST /orders/{id}/cancel",
                operation_id="cancelOrder",
            ),
        ),
        title="openapi.yaml",
    )
    story_ref = SourceReference("jira:PROJ-123", "jira")
    story = ArtifactDescriptor(
        reference=story_ref,
        revision="r1",
        kind=ArtifactKind.STORY,
        contexts=(ContextAssignment("business", "role_default"),),
        external_keys=("PROJ-123",),
        title="Story",
    )
    index.upsert(api)
    index.upsert(story)
    catalog.upsert(_catalog(api_ref))
    catalog.upsert(_catalog(story_ref))

    github_assoc = SourceAssociation(
        project_id=_PROJECT,
        scope=SourceScope("github", "repo", "acme/proj-orders"),
        state=AssociationState.CONFIRMED,
        roles=("backend",),
        evidence=(),
        created_by="alice",
        version=1,
    )
    associations = (_assoc("business"), github_assoc)

    def project_ids_for(reference: SourceReference) -> tuple[str, ...]:
        return (_PROJECT,)

    def associations_for(reference: SourceReference, project_id: str) -> tuple:
        del project_id
        if reference.source_type == "jira":
            return (_assoc("business"),)
        return (github_assoc,)

    use_case = AssembleProjectContext(
        read_check=lambda _c, _p: True,
        lookup=LookupArtifacts(
            index, catalog, project_ids_for=project_ids_for
        ),
        list_relationships=ListArtifactRelationships(
            store,
            index,
            project_exists=lambda _p: True,
            project_ids_for=project_ids_for,
            inverse_names=RELATION_INVERSE_NAMES,
        ),
        retrieve=_Retrieve(),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=_Chunks({story_ref: "Story", api_ref: "openapi: 3.0.3\n"}),
        associations_for=associations_for,
        associations_for_project=lambda _p: associations,
        vocabulary=_Vocab(),
        max_input_length=10_000,
    )
    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=_caller(),
            anchors=("PROJ-123", "cancelOrder"),
        )
    )
    assert bundle.context_status["api_contract"].status is ContextOutcome.AVAILABLE
    assert bundle.context_status["api_contract"].associations
