"""Cross-workspace uniqueness for lookup-only filename aliases (#767)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from application.artifact.lookup import LookupArtifacts
from application.contracts import RetrieveRequest
from application.cross_workspace.retrieve import (
    CrossWorkspaceRetrievalError,
    CrossWorkspaceRewriteAndRetrieve,
    workspace_id_from_hit,
)
from application.retrieve_knowledge import RetrieveKnowledge
from application.sync.vector_store_consistency import (
    VectorStoreOutOfSync,
    require_sources_vector_sync,
)
from domain.artifact.models import ArtifactDescriptor
from domain.auth.models import WorkspaceMembership
from domain.auth.principal import Principal
from domain.errors import VectorStoreError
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
    out_of_sync_ids: frozenset[str] = frozenset(),
    verify_hit_sources: bool = False,
) -> RetrieveKnowledge:
    store = InMemoryVectorStore()
    catalog = InMemoryDocumentCatalog()
    for chunk in extra_chunks:
        store.upsert([EmbeddedChunk(chunk=chunk, vector=vector_for(chunk.content))])
    index = _Index(*descriptors)
    for descriptor in descriptors:
        catalog.upsert(_catalog_row(descriptor))
        if (
            indexed_chunks
            and descriptor.reference.source_id not in out_of_sync_ids
        ):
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
    verify = None
    if verify_hit_sources:
        verify = lambda refs: require_sources_vector_sync(catalog, store, refs)
    return RetrieveKnowledge(
        StubEmbeddingModel(),
        store,
        max_input_length=10_000,
        artifact_lookup=lookup,
        project_ids_for=project_ids_for,
        descriptor_for=index.get,
        verify_hit_sources=verify,
    )


def _orchestrator(
    retrieves: dict[str, RetrieveKnowledge],
    *,
    readable: tuple[str, ...] = (_READABLE,),
    rewritten: str = _QUERY,
    retrieve_for_workspace=None,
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
    factory = retrieve_for_workspace or (lambda ws: retrieves[ws])
    return CrossWorkspaceRewriteAndRetrieve(
        _Rewriter(rewritten),
        memberships=memberships,
        principal=principal,
        policy_for_workspace=lambda _ws: _FixedPolicy(readable),
        retrieve_for_workspace=factory,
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


def test_out_of_sync_ambiguous_readme_does_not_fail_refunds_answer() -> None:
    readmes = tuple(
        _describe(f"p{index:02d}/README.md", owner="acme", repo="shopnova")
        for index in range(8)
    )
    broken = readmes[0].reference.source_id
    retrieve = _workspace_retrieve(
        *readmes,
        extra_chunks=(_refunds_chunk("acme", "shopnova"),),
        indexed_chunks=True,
        out_of_sync_ids=frozenset({broken}),
        verify_hit_sources=True,
    )

    result = _orchestrator({"ws_shopnova": retrieve}).execute(
        RetrieveRequest(query=_QUERY, retrieval_limit=5)
    )
    source_ids = {hit.chunk.source_id for hit in result.hits}

    assert "acme/shopnova:docs/refunds.md" in source_ids
    assert broken not in source_ids


def test_unique_pinned_out_of_sync_file_still_raises() -> None:
    api = _describe("shopnova/api.py", owner="acme", repo="r")
    retrieve = _workspace_retrieve(
        api,
        indexed_chunks=True,
        out_of_sync_ids=frozenset({api.reference.source_id}),
        verify_hit_sources=True,
    )
    query = "explain shopnova/api.py"

    with pytest.raises(VectorStoreOutOfSync):
        _orchestrator({"ws_r": retrieve}, rewritten=query).execute(
            RetrieveRequest(query=query, retrieval_limit=5)
        )


def test_retrieve_factory_runs_once_per_workspace_with_many_exact_hits() -> None:
    readmes = tuple(
        _describe(f"p{index:02d}/README.md", owner="acme", repo="shopnova")
        for index in range(20)
    )
    retrieve = _workspace_retrieve(
        *readmes,
        extra_chunks=(_refunds_chunk("acme", "shopnova"),),
        indexed_chunks=False,
    )
    calls = {"count": 0}

    def factory(workspace_id: str) -> RetrieveKnowledge:
        calls["count"] += 1
        return retrieve if workspace_id == "ws_shopnova" else retrieve

    _orchestrator(
        {"ws_shopnova": retrieve},
        retrieve_for_workspace=factory,
    ).execute(RetrieveRequest(query=_QUERY, retrieval_limit=5))

    assert calls["count"] == 1


def test_same_file_in_two_workspaces_keeps_unique_path_pin() -> None:
    api = _describe("shopnova/api.py", owner="acme", repo="r")
    retrieves = {
        "ws_a": _workspace_retrieve(api, indexed_chunks=False),
        "ws_b": _workspace_retrieve(api, indexed_chunks=False),
    }

    for query in (
        "explain shopnova/api.py",
        "explain acme/r:shopnova/api.py",
    ):
        result = _orchestrator(retrieves, rewritten=query).execute(
            RetrieveRequest(query=query, retrieval_limit=5)
        )
        source_ids = [hit.chunk.source_id for hit in result.hits]
        assert source_ids == [api.reference.source_id]


def test_same_path_in_two_repositories_stays_ambiguous() -> None:
    first = _describe("shopnova/api.py", owner="acme", repo="r")
    second = _describe("shopnova/api.py", owner="acme", repo="other")
    retrieves = {
        "ws_r": _workspace_retrieve(
            first,
            extra_chunks=(_refunds_chunk("acme", "r"),),
            indexed_chunks=False,
        ),
        "ws_other": _workspace_retrieve(second, indexed_chunks=False),
    }
    query = "explain shopnova/api.py"

    result = _orchestrator(retrieves, rewritten=query).execute(
        RetrieveRequest(query=query, retrieval_limit=5)
    )
    source_ids = {hit.chunk.source_id for hit in result.hits}

    assert first.reference.source_id not in source_ids
    assert second.reference.source_id not in source_ids
    assert "acme/r:docs/refunds.md" in source_ids


def test_copies_of_one_file_do_not_fill_every_slot() -> None:
    api = _describe("shopnova/api.py", owner="acme", repo="r")
    retrieves = {
        "ws_a": _workspace_retrieve(api, indexed_chunks=False),
        "ws_b": _workspace_retrieve(api, indexed_chunks=False),
    }
    query = "explain shopnova/api.py"

    result = _orchestrator(retrieves, rewritten=query).execute(
        RetrieveRequest(query=query, retrieval_limit=2)
    )

    assert len(result.hits) == 1
    assert result.hits[0].chunk.source_id == api.reference.source_id


def _issue_descriptor() -> ArtifactDescriptor:
    return ArtifactDescriptor(
        reference=SourceReference("cloud/PROJ:PROJ-7", SourceType.JIRA),
        revision="rev-1",
        kind="work_item",
        external_keys=("PROJ-7",),
        title="PROJ-7",
    )


def test_issue_key_in_two_workspaces_keeps_both_copies() -> None:
    issue = _issue_descriptor()
    retrieves = {
        "ws_a": _workspace_retrieve(issue, indexed_chunks=False),
        "ws_b": _workspace_retrieve(issue, indexed_chunks=False),
    }
    query = "explain PROJ-7"

    result = _orchestrator(retrieves, rewritten=query).execute(
        RetrieveRequest(query=query, retrieval_limit=5)
    )
    workspaces = {
        workspace_id_from_hit(hit)
        for hit in result.hits
        if hit.chunk.source_id == issue.reference.source_id
    }

    assert workspaces == {"ws_a", "ws_b"}


def test_explicit_identifier_in_two_workspaces_keeps_both_copies() -> None:
    issue = _issue_descriptor()
    retrieves = {
        "ws_a": _workspace_retrieve(issue, indexed_chunks=False),
        "ws_b": _workspace_retrieve(issue, indexed_chunks=False),
    }

    result = _orchestrator(retrieves, rewritten="").execute(
        RetrieveRequest(query="", retrieval_limit=5, identifiers=("PROJ-7",))
    )
    workspaces = {
        workspace_id_from_hit(hit)
        for hit in result.hits
        if hit.chunk.source_id == issue.reference.source_id
    }

    assert workspaces == {"ws_a", "ws_b"}


def test_pinned_consistency_store_failure_is_retrieval_error() -> None:
    issue = _issue_descriptor()
    retrieve = _workspace_retrieve(issue, indexed_chunks=False)
    original = retrieve.assert_hit_sources_consistent

    def flaky(hits: tuple[object, ...] | list[object]) -> None:
        if hits:
            raise VectorStoreError("store down")
        original(hits)

    retrieve.assert_hit_sources_consistent = flaky  # type: ignore[method-assign]
    query = "explain PROJ-7"

    with pytest.raises(CrossWorkspaceRetrievalError):
        _orchestrator({"ws_a": retrieve}, rewritten=query).execute(
            RetrieveRequest(query=query, retrieval_limit=5)
        )


def test_pooled_pin_catalog_failure_is_retrieval_error() -> None:
    issue = _issue_descriptor()
    retrieve = _workspace_retrieve(issue, indexed_chunks=False)

    def boom(_reference: SourceReference) -> ArtifactDescriptor | None:
        raise RuntimeError("catalog down")

    retrieve._descriptor_for = boom  # type: ignore[method-assign]
    query = "explain PROJ-7"

    with pytest.raises(CrossWorkspaceRetrievalError):
        _orchestrator({"ws_a": retrieve}, rewritten=query).execute(
            RetrieveRequest(query=query, retrieval_limit=5)
        )
