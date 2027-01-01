"""GitHub path/basename identifiers retrieve indexed code files (#767)."""

from __future__ import annotations

from datetime import UTC, datetime

from application.artifact.lookup import LookupArtifacts
from application.citations import build_citations
from application.contracts import RetrieveRequest
from application.retrieve_knowledge import RetrieveKnowledge
from domain.artifact.models import ArtifactDescriptor
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    DocumentChunk,
    EmbeddedChunk,
    SourceDocument,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from infrastructure.connectors.github.artifact_extractor import (
    GitHubArtifactDescriptorExtractor,
)
from test.document_doubles import InMemoryDocumentCatalog
from test.doubles import InMemoryVectorStore, StubEmbeddingModel, vector_for

_NOW = datetime(2026, 1, 1, tzinfo=UTC)
_SHOPNOVA = "prj_shopnova"
_OTHER = "prj_other"


def _file_document(
    path: str,
    *,
    owner: str = "acme",
    repo: str = "shopnova",
    content: str = "print('ok')\n",
) -> SourceDocument:
    extra = {
        "github_owner": owner,
        "github_repo": repo,
        "github_path": path,
        "github_blob_sha": "sha-file",
        "github_url": f"https://github.com/{owner}/{repo}/blob/main/{path}",
        "file_name": path.rsplit("/", 1)[-1],
    }
    return SourceDocument(
        SourceMetadata(
            reference=SourceReference(f"{owner}/{repo}:{path}", SourceType.GITHUB),
            title=path.rsplit("/", 1)[-1],
            provider="github",
            content_format="text",
            extra=extra,
        ),
        content,
    )


def _describe(path: str, **kwargs: str) -> ArtifactDescriptor:
    descriptor = GitHubArtifactDescriptorExtractor().describe(
        _file_document(path, **kwargs)
    )
    assert descriptor is not None
    return descriptor


def _chunk(descriptor: ArtifactDescriptor, content: str) -> DocumentChunk:
    return DocumentChunk(
        metadata=SourceMetadata(
            descriptor.reference,
            title=descriptor.title,
        ),
        index=0,
        content=content,
    )


def _catalog_row(descriptor: ArtifactDescriptor) -> CatalogDocument:
    return CatalogDocument(
        reference=descriptor.reference,
        file_name=descriptor.title or "file",
        title=descriptor.title or "file",
        content_format="text",
        status=CatalogStatus.READY,
        created_at=_NOW,
        updated_at=_NOW,
        chunk_count=1,
        error=None,
        revision=descriptor.revision,
    )


class _Index:
    def __init__(self, *descriptors: ArtifactDescriptor) -> None:
        self._descriptors = descriptors
        self._by_key: dict[str, list[ArtifactDescriptor]] = {}
        for descriptor in descriptors:
            for key in descriptor.external_keys:
                self._by_key.setdefault(key, []).append(descriptor)

    def upsert(self, descriptor: ArtifactDescriptor) -> None: ...
    def remove(self, reference: SourceReference) -> None: ...
    def get(self, reference: SourceReference) -> ArtifactDescriptor | None:
        for descriptor in self._descriptors:
            if descriptor.reference == reference:
                return descriptor
        return None

    def find_by_key(self, keys: tuple[str, ...]) -> tuple[ArtifactDescriptor, ...]:
        found: list[ArtifactDescriptor] = []
        seen: set[tuple[str, str]] = set()
        for key in keys:
            for descriptor in self._by_key.get(key, ()):
                ref = (
                    descriptor.reference.source_type,
                    descriptor.reference.source_id,
                )
                if ref not in seen:
                    seen.add(ref)
                    found.append(descriptor)
        return tuple(found)

    def list_for_scope(
        self, *, source_type: str | None = None
    ) -> tuple[ArtifactDescriptor, ...]:
        return self._descriptors


def _project_ids(reference: SourceReference) -> tuple[str, ...]:
    if reference.source_id.startswith("acme/other:"):
        return (_OTHER,)
    return (_SHOPNOVA,)


def _retrieve(
    *descriptors: ArtifactDescriptor,
    extra_chunks: tuple[DocumentChunk, ...] = (),
    indexed_chunks: bool = True,
) -> RetrieveKnowledge:
    store = InMemoryVectorStore()
    catalog = InMemoryDocumentCatalog()
    for descriptor in descriptors:
        catalog.upsert(_catalog_row(descriptor))
        if indexed_chunks:
            chunk = _chunk(descriptor, f"body of {descriptor.reference.source_id}")
            store.upsert([EmbeddedChunk(chunk=chunk, vector=vector_for(chunk.content))])
    for chunk in extra_chunks:
        store.upsert([EmbeddedChunk(chunk=chunk, vector=vector_for(chunk.content))])
    lookup = LookupArtifacts(
        _Index(*descriptors),
        catalog,
        project_ids_for=_project_ids,
    )
    return RetrieveKnowledge(
        StubEmbeddingModel(),
        store,
        max_input_length=10_000,
        artifact_lookup=lookup,
        project_ids_for=_project_ids,
        descriptor_for=_Index(*descriptors).get,
    )


def test_identifier_api_py_retrieves_indexed_shopnova_file() -> None:
    api = _describe("shopnova/api.py")
    retrieve = _retrieve(api)

    response = retrieve.execute(
        RetrieveRequest(
            query="",
            retrieval_limit=5,
            project_id=_SHOPNOVA,
            identifiers=("api.py",),
        )
    )

    assert len(response.hits) == 1
    assert response.hits[0].chunk.source_id == "acme/shopnova:shopnova/api.py"


def test_identifier_sre_list_js_retrieves_indexed_file() -> None:
    sre = _describe("sre_list.js")
    retrieve = _retrieve(sre)

    response = retrieve.execute(
        RetrieveRequest(
            query="",
            retrieval_limit=5,
            project_id=_SHOPNOVA,
            identifiers=("sre_list.js",),
        )
    )

    assert len(response.hits) == 1
    assert response.hits[0].chunk.source_id == "acme/shopnova:sre_list.js"


def test_path_identifier_shopnova_api_py_retrieves_exact_file() -> None:
    api = _describe("shopnova/api.py")
    other = _describe("other/api.py")
    retrieve = _retrieve(api, other)

    response = retrieve.execute(
        RetrieveRequest(
            query="",
            retrieval_limit=5,
            project_id=_SHOPNOVA,
            identifiers=("shopnova/api.py",),
        )
    )

    assert [hit.chunk.source_id for hit in response.hits] == [
        "acme/shopnova:shopnova/api.py"
    ]


def test_query_token_path_ranks_exact_github_file_first() -> None:
    api = _describe("shopnova/api.py")
    decoy = DocumentChunk(
        metadata=SourceMetadata(
            SourceReference("acme/shopnova:decoy.py", SourceType.GITHUB),
            title="decoy.py",
        ),
        index=0,
        content="shopnova/api.py endpoint handlers",
    )
    retrieve = _retrieve(api, extra_chunks=(decoy,))

    response = retrieve.execute(
        RetrieveRequest(
            query="shopnova/api.py",
            retrieval_limit=5,
            project_id=_SHOPNOVA,
        )
    )

    assert response.hits
    assert response.hits[0].chunk.source_id == "acme/shopnova:shopnova/api.py"
    citations = build_citations(response.hits)
    assert citations[0].reference.source_id == "acme/shopnova:shopnova/api.py"
    assert citations[0].quote == "body of acme/shopnova:shopnova/api.py"
    assert citations[0].chunk_index == 0


def test_exact_basename_ranks_ahead_of_hybrid_decoy() -> None:
    sre = _describe("sre_list.js")
    decoy = DocumentChunk(
        metadata=SourceMetadata(
            SourceReference("acme/shopnova:unrelated.py", SourceType.GITHUB),
            title="unrelated.py",
        ),
        index=0,
        content="sre_list.js inventory helpers",
    )
    retrieve = _retrieve(sre, extra_chunks=(decoy,))

    response = retrieve.execute(
        RetrieveRequest(
            query="list SRE inventory sre_list.js",
            retrieval_limit=2,
            project_id=_SHOPNOVA,
            identifiers=("sre_list.js",),
        )
    )

    assert response.hits[0].chunk.source_id == "acme/shopnova:sre_list.js"


def test_out_of_scope_github_file_excluded_by_project_id() -> None:
    other = _describe("shopnova/api.py", repo="other")
    retrieve = _retrieve(other)

    response = retrieve.execute(
        RetrieveRequest(
            query="",
            retrieval_limit=5,
            project_id=_SHOPNOVA,
            identifiers=("api.py", "shopnova/api.py"),
        )
    )

    assert response.hits == ()


def test_duplicate_basename_path_keys_stay_project_scoped() -> None:
    scripts = _describe("scripts/seed_phase2.py")
    nested = _describe("shopnova/scripts/seed_phase2.py")
    retrieve = _retrieve(scripts, nested)

    by_basename = retrieve.execute(
        RetrieveRequest(
            query="",
            retrieval_limit=5,
            project_id=_SHOPNOVA,
            identifiers=("seed_phase2.py",),
        )
    )
    by_path = retrieve.execute(
        RetrieveRequest(
            query="",
            retrieval_limit=5,
            project_id=_SHOPNOVA,
            identifiers=("shopnova/scripts/seed_phase2.py",),
        )
    )

    assert {hit.chunk.source_id for hit in by_basename.hits} == {
        "acme/shopnova:scripts/seed_phase2.py",
        "acme/shopnova:shopnova/scripts/seed_phase2.py",
    }
    assert [hit.chunk.source_id for hit in by_path.hits] == [
        "acme/shopnova:shopnova/scripts/seed_phase2.py"
    ]


def test_unique_basename_query_token_pins_ahead_of_hybrid() -> None:
    sre = _describe("sre_list.js")
    decoy = DocumentChunk(
        metadata=SourceMetadata(
            SourceReference("acme/shopnova:unrelated.py", SourceType.GITHUB),
            title="unrelated.py",
        ),
        index=0,
        content="sre_list.js inventory helpers",
    )
    retrieve = _retrieve(sre, extra_chunks=(decoy,))

    response = retrieve.execute(
        RetrieveRequest(
            query="list SRE inventory sre_list.js",
            retrieval_limit=2,
            project_id=_SHOPNOVA,
        )
    )

    assert response.hits
    assert response.hits[0].chunk.source_id == "acme/shopnova:sre_list.js"


def _refunds_chunk() -> DocumentChunk:
    return DocumentChunk(
        metadata=SourceMetadata(
            SourceReference("acme/shopnova:docs/refunds.md", SourceType.GITHUB),
            title="refunds.md",
        ),
        index=3,
        content="Refunds are described in the refunds policy.",
    )


def _retrieve_with_refunds_first(
    *descriptors: ArtifactDescriptor,
) -> RetrieveKnowledge:
    store = InMemoryVectorStore()
    catalog = InMemoryDocumentCatalog()
    refunds = _refunds_chunk()
    store.upsert([EmbeddedChunk(chunk=refunds, vector=vector_for(refunds.content))])
    for descriptor in descriptors:
        catalog.upsert(_catalog_row(descriptor))
        chunk = _chunk(descriptor, f"body of {descriptor.reference.source_id}")
        store.upsert([EmbeddedChunk(chunk=chunk, vector=vector_for(chunk.content))])
    lookup = LookupArtifacts(
        _Index(*descriptors),
        catalog,
        project_ids_for=_project_ids,
    )
    return RetrieveKnowledge(
        StubEmbeddingModel(),
        store,
        max_input_length=10_000,
        artifact_lookup=lookup,
        project_ids_for=_project_ids,
        descriptor_for=_Index(*descriptors).get,
    )


def test_ambiguous_basename_in_query_does_not_displace_hybrid() -> None:
    readmes = tuple(_describe(f"pkg{index:02d}/README.md") for index in range(8))
    retrieve = _retrieve_with_refunds_first(*readmes)
    request = RetrieveRequest(
        query="how does README.md describe refunds",
        retrieval_limit=5,
        project_id=_SHOPNOVA,
    )

    raw = retrieve.raw_retrieve_candidates(request, workspace_id="ws_shopnova")
    response = retrieve.execute(request)

    assert {hit.chunk.source_id for hit in raw.exact} == {
        descriptor.reference.source_id for descriptor in readmes
    }
    assert response.hits
    assert response.hits[0].chunk.source_id == "acme/shopnova:docs/refunds.md"
    readme_sources = {
        hit.chunk.source_id
        for hit in response.hits
        if hit.chunk.source_id.endswith("/README.md")
        or hit.chunk.source_id.endswith(":README.md")
    }
    assert len(readme_sources) < 5


def test_identifier_readme_still_returns_same_named_files() -> None:
    readmes = tuple(_describe(f"pkg{index:02d}/README.md") for index in range(8))
    retrieve = _retrieve(*readmes)

    response = retrieve.execute(
        RetrieveRequest(
            query="",
            retrieval_limit=8,
            project_id=_SHOPNOVA,
            identifiers=("README.md",),
        )
    )

    assert {hit.chunk.source_id for hit in response.hits} == {
        descriptor.reference.source_id for descriptor in readmes
    }


def _openapi_document(path: str) -> SourceDocument:
    spec = """
openapi: 3.0.3
info:
  title: Orders
  version: 1.0.0
paths:
  /orders/{orderId}/cancel:
    post:
      operationId: cancelOrder
      summary: Cancel an unpaid order
      responses:
        "200":
          description: cancelled
"""
    document = _file_document(path)
    return type(document)(document.metadata, spec)


def test_shared_operation_id_in_query_pins_every_match() -> None:
    v1 = GitHubArtifactDescriptorExtractor().describe(
        _openapi_document("api/v1/openapi.yaml")
    )
    v2 = GitHubArtifactDescriptorExtractor().describe(
        _openapi_document("api/v2/openapi.yaml")
    )
    assert v1 is not None
    assert v2 is not None
    retrieve = _retrieve_with_refunds_first(v1, v2)

    response = retrieve.execute(
        RetrieveRequest(
            query="what does cancelOrder do",
            retrieval_limit=5,
            project_id=_SHOPNOVA,
        )
    )

    assert {hit.chunk.source_id for hit in response.hits[:2]} == {
        v1.reference.source_id,
        v2.reference.source_id,
    }


def test_shared_jira_key_in_query_pins_every_match() -> None:
    first = ArtifactDescriptor(
        reference=SourceReference("cloud-a/PROJ:PROJ-7", SourceType.JIRA),
        revision="r1",
        kind="story",
        external_keys=("PROJ-7",),
        title="PROJ-7",
    )
    second = ArtifactDescriptor(
        reference=SourceReference("cloud-b/PROJ:PROJ-7", SourceType.JIRA),
        revision="r1",
        kind="story",
        external_keys=("PROJ-7",),
        title="PROJ-7",
    )
    retrieve = _retrieve_with_refunds_first(first, second)

    response = retrieve.execute(
        RetrieveRequest(
            query="show PROJ-7",
            retrieval_limit=5,
            project_id=_SHOPNOVA,
        )
    )

    assert {hit.chunk.source_id for hit in response.hits[:2]} == {
        first.reference.source_id,
        second.reference.source_id,
    }
