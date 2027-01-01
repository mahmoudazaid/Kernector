"""Cross-workspace uniqueness for lookup-only filename aliases (#767)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from application.artifact.lookup import LookupArtifacts
from application.contracts import RetrieveRequest
from application.cross_workspace.retrieve import CrossWorkspaceRewriteAndRetrieve
from application.retrieve_knowledge import RetrieveKnowledge
from domain.artifact.models import ArtifactDescriptor
from domain.auth.models import WorkspaceMembership
from domain.auth.principal import Principal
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
from domain.project.access import ProjectAccessCaller
from infrastructure.connectors.github.artifact_extractor import (
    GitHubArtifactDescriptorExtractor,
)
from test.document_doubles import InMemoryDocumentCatalog
from test.doubles import InMemoryVectorStore, StubEmbeddingModel, vector_for

_NOW = datetime(2026, 1, 1, tzinfo=UTC)
_READABLE = "prj_readable"
_SECRET = "prj_secret"
_QUERY = "how does README.md describe refunds"


class _MemMemberships:
    def __init__(self, rows: list[WorkspaceMembership]) -> None:
        self.rows = rows

    def list_memberships(self, principal_id: str) -> tuple[WorkspaceMembership, ...]:
        return tuple(row for row in self.rows if row.principal_id == principal_id)


@dataclass(frozen=True, slots=True)
class _FixedPolicy:
    readable: tuple[str, ...]

    def can_read(self, caller: ProjectAccessCaller, project_id: str) -> bool:
        del caller
        return project_id in self.readable

    def readable_projects(self, caller: ProjectAccessCaller) -> tuple[str, ...]:
        del caller
        return self.readable


class _Rewriter:
    def __init__(self, rewritten: str) -> None:
        self.rewritten = rewritten

    def rewrite(self, query: str) -> str:
        del query
        return self.rewritten


def _file_document(path: str, *, owner: str, repo: str) -> SourceDocument:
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
        "readme body\n",
    )


def _describe(path: str, *, owner: str, repo: str) -> ArtifactDescriptor:
    descriptor = GitHubArtifactDescriptorExtractor().describe(
        _file_document(path, owner=owner, repo=repo)
    )
    assert descriptor is not None
    return descriptor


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
        del source_type
        return self._descriptors


def _refunds_chunk(owner: str, repo: str) -> DocumentChunk:
    return DocumentChunk(
        metadata=SourceMetadata(
            SourceReference(f"{owner}/{repo}:docs/refunds.md", SourceType.GITHUB),
            title="refunds.md",
        ),
        index=3,
        content="Refunds are described in the refunds policy.",
    )


def _workspace_retrieve(
    *descriptors: ArtifactDescriptor,
    extra_chunks: tuple[DocumentChunk, ...] = (),
    indexed_chunks: bool = True,
    project_map: dict[str, tuple[str, ...]] | None = None,
) -> RetrieveKnowledge:
    store = InMemoryVectorStore()
    catalog = InMemoryDocumentCatalog()
    for chunk in extra_chunks:
        store.upsert([EmbeddedChunk(chunk=chunk, vector=vector_for(chunk.content))])
    index = _Index(*descriptors)
    for descriptor in descriptors:
        catalog.upsert(_catalog_row(descriptor))
        if indexed_chunks:
            chunk = DocumentChunk(
                metadata=SourceMetadata(
                    descriptor.reference,
                    title=descriptor.title,
                ),
                index=0,
                content=f"body of {descriptor.reference.source_id}",
            )
            store.upsert(
                [EmbeddedChunk(chunk=chunk, vector=vector_for(chunk.content))]
            )

    def project_ids_for(reference: SourceReference) -> tuple[str, ...]:
        mapping = project_map or {}
        return mapping.get(reference.source_id, (_READABLE,))

    lookup = LookupArtifacts(index, catalog, project_ids_for=project_ids_for)
    return RetrieveKnowledge(
        StubEmbeddingModel(),
        store,
        max_input_length=10_000,
        artifact_lookup=lookup,
        project_ids_for=project_ids_for,
        descriptor_for=index.get,
    )


def _orchestrator(
    retrieves: dict[str, RetrieveKnowledge],
    *,
    readable: tuple[str, ...] = (_READABLE,),
) -> CrossWorkspaceRewriteAndRetrieve:
    principal = Principal(user_id="usr_a", username="alice")
    memberships = _MemMemberships(
        [
            WorkspaceMembership(
                principal_id="usr_a",
                workspace_id=workspace_id,
                role="member",
                status="active",
            )
            for workspace_id in retrieves
        ]
    )
    return CrossWorkspaceRewriteAndRetrieve(
        _Rewriter(_QUERY),
        memberships=memberships,
        principal=principal,
        policy_for_workspace=lambda _ws: _FixedPolicy(readable),
        retrieve_for_workspace=lambda ws: retrieves[ws],
        hybrid_alpha=0.5,
        hybrid_enabled=False,
        max_input_length=10_000,
        max_workers=4,
    )


def test_pooled_ambiguous_basename_does_not_flood_workspaces() -> None:
    retrieves: dict[str, RetrieveKnowledge] = {}
    for index in range(6):
        repo = f"ws{index:02d}"
        readme = _describe("README.md", owner="acme", repo=repo)
        retrieves[f"ws_{repo}"] = _workspace_retrieve(
            readme,
            extra_chunks=(_refunds_chunk("acme", repo),),
            indexed_chunks=False,
        )

    result = _orchestrator(retrieves).execute(
        RetrieveRequest(query=_QUERY, retrieval_limit=5)
    )
    refund_sources = {
        hit.chunk.source_id
        for hit in result.hits
        if hit.chunk.source_id.endswith(":docs/refunds.md")
    }
    readme_sources = {
        hit.chunk.source_id
        for hit in result.hits
        if hit.chunk.source_id.endswith(":README.md")
    }

    assert refund_sources
    assert len(readme_sources) < 5


def test_unreadable_duplicate_basename_does_not_block_readable_pin() -> None:
    readable = _describe("docs/README.md", owner="acme", repo="shopnova")
    unreadable = _describe("secret/README.md", owner="acme", repo="shopnova")
    retrieve = _workspace_retrieve(
        readable,
        unreadable,
        extra_chunks=(_refunds_chunk("acme", "shopnova"),),
        indexed_chunks=False,
        project_map={
            readable.reference.source_id: (_READABLE,),
            unreadable.reference.source_id: (_SECRET,),
        },
    )

    result = _orchestrator({"ws_shopnova": retrieve}).execute(
        RetrieveRequest(query=_QUERY, retrieval_limit=5)
    )
    source_ids = {hit.chunk.source_id for hit in result.hits}

    assert readable.reference.source_id in source_ids
    assert unreadable.reference.source_id not in source_ids
