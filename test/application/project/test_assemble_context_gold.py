"""AC1 gold fixture assertion for AssembleProjectContext (#673)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import yaml

from application.artifact.lookup import LookupArtifacts
from application.contracts import RetrieveResponse
from application.project.assemble_context import (
    AssembleProjectContext,
    AssembleProjectContextRequest,
)
from application.relationship.list import ListArtifactRelationships
from application.relationship.match import MatchProjectReferences
from application.relationship.record import RecordExplicitRelationships
from domain.artifact.kinds import ArtifactKind
from domain.artifact.models import ArtifactDescriptor, ContextAssignment
from domain.auth.principal import Principal
from domain.knowledge import (
    CatalogDocument,
    CatalogStatus,
    ChunkPage,
    DocumentChunk,
    ScoredChunk,
    SourceDocument,
    SourceMetadata,
    SourceReference,
)
from domain.project.access import ProjectAccessCaller
from domain.project.models import (
    AssociationState,
    SourceAssociation,
    SourceScope,
)
from domain.relationship.matching import MatchLimits
from infrastructure.artifact.sql_index import SqlArtifactIndex
from infrastructure.connectors.github.artifact_extractor import (
    GitHubArtifactDescriptorExtractor,
)
from infrastructure.connectors.jira.link_extractor import (
    PROVIDER_LINKS_EXTRA_KEY,
    JiraExplicitLinkExtractor,
    build_provider_links_payload,
    decode_provider_links_raw,
    encode_provider_links,
)
from infrastructure.project.token_counter import CharacterTokenCounter
from infrastructure.relationship.sql_store import SqlRelationshipStore
from packs.software_delivery.relationship.matchers.doc import KeyMentionDocMatcher
from packs.software_delivery.relationship.matchers.header import KeyMentionHeaderMatcher
from packs.software_delivery.relationship.matchers.tag import KeyMentionTagMatcher
from packs.software_delivery.relationship.types import (
    CONTEXT_RELATIONS,
    RELATION_INVERSE_NAMES,
)
from test.document_doubles import InMemoryDocumentCatalog
from test.fixtures.project_intelligence.loader import fixture_path

_NOW = datetime(2026, 10, 1, tzinfo=UTC)
_PROJECT = "prj_proj"
_LIMITS = MatchLimits(
    max_content_bytes=1_048_576,
    max_mentions=100,
    max_catalogue_entries=10_000,
    max_compiled_pattern_size=65_536,
)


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
        connector_id="c1",
    )


def _desc(
    source_id: str,
    key: str,
    *,
    source_type: str,
    kind: ArtifactKind,
    title: str,
    contexts: tuple[ContextAssignment, ...] = (
        ContextAssignment("business", "role_default"),
    ),
) -> ArtifactDescriptor:
    return ArtifactDescriptor(
        reference=SourceReference(source_id, source_type),
        revision="r1",
        kind=kind,
        contexts=contexts,
        external_keys=(key,),
        title=title,
    )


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
    def __init__(self, hits: tuple[ScoredChunk, ...] = ()) -> None:
        self._hits = hits

    def execute(self, request):  # type: ignore[no-untyped-def]
        del request
        return RetrieveResponse(hits=self._hits)


def _jira_source(key: str, source_id: str, issue: dict[str, object]) -> SourceDocument:
    fields = issue.get("fields")
    if not isinstance(fields, dict):
        fields = {}
    payload = build_provider_links_payload(issue_key=key, fields=fields)
    return SourceDocument(
        SourceMetadata(
            reference=SourceReference(source_id, "jira"),
            title=key,
            provider="jira",
            content_format="json",
            extra={
                "jira_issue_key": key,
                PROVIDER_LINKS_EXTRA_KEY: encode_provider_links(payload),
            },
        ),
        json.dumps(issue),
    )


def _github_source(
    source_id: str,
    content: str,
    *,
    path: str,
    roles: str = "",
) -> SourceDocument:
    body = source_id.removeprefix("github:")
    repo_part, _, file_path = body.partition(":")
    owner_name, _, repo_name = repo_part.partition("/")
    extra = {
        "github_owner": owner_name or "acme",
        "github_repo": repo_name or "proj",
        "github_path": file_path or path,
        "github_blob_sha": "r1",
        "github_url": f"https://github.com/{owner_name}/{repo_name}/blob/main/{path}",
        "file_name": path.rsplit("/", 1)[-1],
    }
    if roles:
        extra["association_roles"] = roles
    return SourceDocument(
        SourceMetadata(
            reference=SourceReference(source_id, "github"),
            title=path.rsplit("/", 1)[-1],
            provider="github",
            content_format="markdown" if path.endswith(".md") else "text",
            extra=extra,
        ),
        content,
    )


def _github_descriptor(
    source_id: str,
    content: str,
    *,
    path: str,
    roles: str = "",
    contexts: tuple[ContextAssignment, ...] = (),
) -> ArtifactDescriptor:
    extractor = GitHubArtifactDescriptorExtractor()
    described = extractor.describe(
        _github_source(source_id, content, path=path, roles=roles)
    )
    assert described is not None
    if contexts:
        return ArtifactDescriptor(
            reference=described.reference,
            revision=described.revision,
            kind=described.kind,
            contexts=contexts,
            external_keys=described.external_keys,
            parts=described.parts,
            title=described.title,
            url=described.url,
        )
    return described


def _related_key(item) -> str:  # type: ignore[no-untyped-def]
    source_id = item.source_id
    if item.source_type == "jira":
        return source_id.rsplit(":", 1)[-1]
    if "docs/orders.md" in source_id:
        return "docs/orders.md"
    if "cancel_order.robot" in source_id:
        return "cancel_order.robot"
    if "orders/cancel.py" in source_id:
        return "orders/cancel.py"
    return source_id.rsplit(":", 1)[-1]


def test_ac1_bundle_matches_gold_context_proj_123(tmp_path: Path) -> None:
    gold = yaml.safe_load(fixture_path("gold", "context_PROJ-123.yaml").read_text())
    db = tmp_path / "catalog.sqlite"
    index = SqlArtifactIndex(db, "ws-a")
    store = SqlRelationshipStore(db, "ws-a")
    catalog = InMemoryDocumentCatalog()

    story = _desc(
        "jira:PROJ-123",
        "PROJ-123",
        source_type="jira",
        kind=ArtifactKind.STORY,
        title="Cancel an order",
    )
    docs_text = fixture_path(
        "acme", "proj-orders", "docs", "orders.md"
    ).read_text(encoding="utf-8")
    code_text = fixture_path(
        "acme", "proj-orders", "orders", "cancel.py"
    ).read_text(encoding="utf-8")
    robot_text = fixture_path(
        "acme", "proj-tests", "tests", "orders", "cancel_order.robot"
    ).read_text(encoding="utf-8")
    docs = _github_descriptor(
        "github:acme/proj-orders:docs/orders.md",
        docs_text,
        path="docs/orders.md",
        contexts=(ContextAssignment("documentation", "path_rule"),),
    )
    assert docs.kind == ArtifactKind.DOCUMENT
    test_issue = _desc(
        "jira:PROJ-140",
        "PROJ-140",
        source_type="jira",
        kind=ArtifactKind.TEST_CASE,
        title="Cancel order test",
    )
    robot = _github_descriptor(
        "github:acme/proj-tests:tests/orders/cancel_order.robot",
        robot_text,
        path="tests/orders/cancel_order.robot",
        contexts=(ContextAssignment("testing", "path_rule"),),
    )
    assert robot.kind == ArtifactKind.AUTOMATED_TEST
    related = _desc(
        "jira:PROJ-130",
        "PROJ-130",
        source_type="jira",
        kind=ArtifactKind.STORY,
        title="Related",
    )
    code = _github_descriptor(
        "github:acme/proj-orders:orders/cancel.py",
        code_text,
        path="orders/cancel.py",
    )
    assert code.kind == ArtifactKind.CODE_FILE
    pay = _desc(
        "jira:PAY-123",
        "PAY-123",
        source_type="jira",
        kind=ArtifactKind.STORY,
        title="PAY decoy",
    )

    texts: dict[SourceReference, str] = {
        story.reference: story.title or story.reference.source_id,
        docs.reference: docs_text,
        test_issue.reference: test_issue.title or test_issue.reference.source_id,
        robot.reference: robot_text,
        related.reference: related.title or related.reference.source_id,
        code.reference: code_text,
        pay.reference: pay.title or pay.reference.source_id,
    }
    for item in (story, docs, test_issue, robot, related, code, pay):
        index.upsert(item)
        catalog.upsert(_catalog(item.reference))

    proj_ids = {
        story.reference: (_PROJECT,),
        docs.reference: (_PROJECT,),
        test_issue.reference: (_PROJECT,),
        robot.reference: (_PROJECT,),
        related.reference: (_PROJECT,),
        code.reference: (_PROJECT,),
        pay.reference: ("prj_pay",),
    }

    def project_ids_for(reference: SourceReference) -> tuple[str, ...]:
        return proj_ids.get(reference, ())

    recorder = RecordExplicitRelationships(
        store,
        index,
        project_ids_for=project_ids_for,
        extractors={"jira": JiraExplicitLinkExtractor()},
        raw_from_document=lambda document: decode_provider_links_raw(
            document.metadata.extra
        ),
    )
    issue_123 = json.loads(
        fixture_path("jira", "PROJ-123.json").read_text(encoding="utf-8")
    )
    recorder.execute(
        _jira_source("PROJ-123", story.reference.source_id, issue_123),
        revision="r1",
    )

    match = MatchProjectReferences(
        store,
        index,
        catalog,
        project_ids_for=project_ids_for,
        matchers=(
            KeyMentionTagMatcher(),
            KeyMentionHeaderMatcher(),
            KeyMentionDocMatcher(),
        ),
        limits=_LIMITS,
        rule_catalogue_version="software_delivery.matchers.v1",
        context_relations=CONTEXT_RELATIONS,
        now=lambda: "2026-10-01T12:00:00Z",
    )
    match.execute(
        _github_source(
            docs.reference.source_id, texts[docs.reference], path="docs/orders.md"
        ),
        revision="r1",
    )
    match.execute(
        _github_source(
            code.reference.source_id, texts[code.reference], path="orders/cancel.py"
        ),
        revision="r1",
    )
    match.execute(
        _github_source(
            robot.reference.source_id,
            texts[robot.reference],
            path="tests/orders/cancel_order.robot",
        ),
        revision="r1",
    )

    list_relationships = ListArtifactRelationships(
        store,
        index,
        project_exists=lambda project_id: project_id == _PROJECT,
        project_ids_for=project_ids_for,
        inverse_names=RELATION_INVERSE_NAMES,
    )
    lookup = LookupArtifacts(index, catalog, project_ids_for=project_ids_for)
    pay_hit = ScoredChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(pay.reference, title="PAY"),
            index=0,
            content="pay decoy",
        ),
        score=0.99,
    )
    use_case = AssembleProjectContext(
        read_check=lambda *_: True,
        lookup=lookup,
        list_relationships=list_relationships,
        retrieve=_Retrieve(hits=(pay_hit,)),
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=_Chunks(texts),
        associations_for=lambda ref, _pid: (
            (
                SourceAssociation(
                    project_id=_PROJECT,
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
            if ref in proj_ids and _PROJECT in proj_ids[ref]
            else ()
        ),
        max_input_length=10_000,
    )

    bundle = use_case.execute(
        AssembleProjectContextRequest(
            project_id=_PROJECT,
            caller=ProjectAccessCaller(
                principal=Principal(user_id="usr_1", username="alice"),
                workspace_id="ws-a",
            ),
            anchors=("PROJ-123",),
            query="cancel order",
        )
    )

    assert [item.source_id for item in bundle.anchors] == ["jira:PROJ-123"]
    related_pairs = {
        (_related_key(item), item.relation_type) for item in bundle.verified_related
    }
    expected = {
        (entry["key"], entry["relation_type"]) for entry in gold["verified_related"]
    }
    assert related_pairs == expected
    assert "PAY-123" not in {key for key, _ in related_pairs}
    assert all(
        "PAY-123" not in item.source_id
        for section in (
            bundle.anchors,
            bundle.verified_related,
            bundle.retrieved_evidence,
            bundle.inferred_related,
            bundle.approved_memory,
        )
        for item in section
    )
    assert bundle.excluded.reasons.get("cross_project", 0) >= 1
    assert all(item.untrusted for item in bundle.anchors)
    assert all(item.untrusted for item in bundle.verified_related)
