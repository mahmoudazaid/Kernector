"""Project-scoped unsupported descriptor scan (#675 review)."""

from __future__ import annotations

from datetime import UTC, datetime

from application.project.context_status import collect_project_descriptor_signals
from domain.artifact.kinds import ArtifactKind
from domain.artifact.models import ArtifactDescriptor, ContextAssignment
from domain.knowledge import CatalogDocument, CatalogStatus, SourceReference
from domain.ports import DocumentCatalog
from domain.project.models import AssociationState, SourceAssociation, SourceScope

_NOW = datetime(2024, 1, 1, tzinfo=UTC)


class _Catalog:
    def __init__(self, docs: dict[SourceReference, CatalogDocument]) -> None:
        self._docs = docs

    def get(self, reference: SourceReference) -> CatalogDocument | None:
        return self._docs.get(reference)

    def all(self) -> tuple[CatalogDocument, ...]:
        return tuple(self._docs.values())


def _doc(ref: SourceReference, revision: str = "r1") -> CatalogDocument:
    return CatalogDocument(
        reference=ref,
        file_name=ref.source_id,
        title=ref.source_id,
        content_format="text",
        status=CatalogStatus.READY,
        created_at=_NOW,
        updated_at=_NOW,
        chunk_count=1,
        error=None,
        revision=revision,
        connector_id="c1",
    )


def _assoc(scope_value: str, *, connector: str = "github") -> SourceAssociation:
    return SourceAssociation(
        project_id="prj",
        scope=SourceScope(connector, "repo", scope_value),
        state=AssociationState.CONFIRMED,
        roles=("api_contract",),
        evidence=(),
        created_by="alice",
        version=1,
    )


def test_scan_skips_unrelated_workspace_descriptors() -> None:
    project_ref = SourceReference("github:acme/proj-api:openapi.yaml", "github")
    other_ref = SourceReference("github:other/repo:openapi.yaml", "github")
    project = ArtifactDescriptor(
        reference=project_ref,
        revision="r1",
        kind=ArtifactKind.API_SPEC,
        contexts=(ContextAssignment("api_contract", "path_rule"),),
        diagnostic="unsupported",
    )
    other = ArtifactDescriptor(
        reference=other_ref,
        revision="r1",
        kind=ArtifactKind.API_SPEC,
        contexts=(ContextAssignment("api_contract", "path_rule"),),
        diagnostic="unsupported",
    )
    catalog: DocumentCatalog = _Catalog(
        {project_ref: _doc(project_ref), other_ref: _doc(other_ref)}
    )
    signals, diagnostics, classified = collect_project_descriptor_signals(
        descriptors=(project, other),
        catalog=catalog,
        project_associations=(_assoc("acme/proj-api"),),
    )
    assert "api_contract" in signals
    assert signals["api_contract"].has_unsupported is True
    assert ("github", "repo", "acme/proj-api") in diagnostics
    assert ("github", "repo", "other/repo") not in diagnostics
    assert ("github", "repo", "acme/proj-api") in classified


def test_scan_respects_descriptor_cap() -> None:
    refs = [
        SourceReference(f"github:acme/proj-api:file-{i}.yaml", "github")
        for i in range(5)
    ]
    descriptors = tuple(
        ArtifactDescriptor(
            reference=ref,
            revision="r1",
            kind=ArtifactKind.API_SPEC,
            contexts=(ContextAssignment("api_contract", "path_rule"),),
            diagnostic="unsupported",
        )
        for ref in refs
    )
    catalog: DocumentCatalog = _Catalog({ref: _doc(ref) for ref in refs})
    _signals, diagnostics, _classified = collect_project_descriptor_signals(
        descriptors=descriptors,
        catalog=catalog,
        project_associations=(_assoc("acme/proj-api"),),
        max_descriptors=2,
    )
    assert diagnostics[("github", "repo", "acme/proj-api")] == "unsupported"
