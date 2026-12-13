"""Project-scoped unsupported descriptor scan (#675 review)."""

from __future__ import annotations

from datetime import UTC, datetime

from application.project.context_status import collect_project_descriptor_signals
from domain.artifact.kinds import ArtifactKind
from domain.artifact.models import ArtifactDescriptor, ContextAssignment
from domain.knowledge import CatalogDocument, CatalogStatus, SourceReference
from domain.ports import DocumentCatalog
from domain.project.models import AssociationState, SourceAssociation, SourceScope
from infrastructure.connectors.github.project_scope import GitHubSourceScopeResolver
from infrastructure.connectors.google_drive.project_scope import (
    GoogleDriveSourceScopeResolver,
)
from infrastructure.connectors.jira.project_scope import JiraSourceScopeResolver

_NOW = datetime(2024, 1, 1, tzinfo=UTC)


class _Catalog:
    def __init__(self, docs: dict[SourceReference, CatalogDocument]) -> None:
        self._docs = docs

    def get(self, reference: SourceReference) -> CatalogDocument | None:
        return self._docs.get(reference)

    def all(self) -> tuple[CatalogDocument, ...]:
        return tuple(self._docs.values())


def _doc(
    ref: SourceReference,
    revision: str = "r1",
    *,
    connector_id: str = "github",
) -> CatalogDocument:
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
        connector_id=connector_id,
    )


def _assoc(
    scope_value: str,
    *,
    connector: str = "github",
    kind: str = "repo",
) -> SourceAssociation:
    return SourceAssociation(
        project_id="prj",
        scope=SourceScope(connector, kind, scope_value),
        state=AssociationState.CONFIRMED,
        roles=("api_contract",),
        evidence=(),
        created_by="alice",
        version=1,
    )


def _descriptor(
    ref: SourceReference,
    *,
    diagnostic: str | None = "unsupported",
) -> ArtifactDescriptor:
    return ArtifactDescriptor(
        reference=ref,
        revision="r1",
        kind=ArtifactKind.API_SPEC,
        contexts=(ContextAssignment("api_contract", "path_rule"),),
        diagnostic=diagnostic,
    )


def test_scan_skips_unrelated_workspace_descriptors() -> None:
    project_ref = SourceReference("acme/proj-api:openapi.yaml", "github")
    other_ref = SourceReference("other/repo:openapi.yaml", "github")
    catalog: DocumentCatalog = _Catalog(
        {project_ref: _doc(project_ref), other_ref: _doc(other_ref)}
    )
    signals, diagnostics, classified = collect_project_descriptor_signals(
        descriptors=(_descriptor(project_ref), _descriptor(other_ref)),
        catalog=catalog,
        project_associations=(_assoc("acme/proj-api"),),
    )
    assert "api_contract" in signals
    assert signals["api_contract"].has_unsupported is True
    assert ("github", "repo", "acme/proj-api") in diagnostics
    assert ("github", "repo", "other/repo") not in diagnostics
    assert ("github", "repo", "acme/proj-api") in classified


def test_scan_skips_sibling_repo_prefix_collision() -> None:
    associated = SourceReference("acme/proj-api:README.md", "github")
    sibling = SourceReference("acme/proj-api-legacy:openapi.yaml", "github")
    catalog: DocumentCatalog = _Catalog(
        {associated: _doc(associated), sibling: _doc(sibling)}
    )
    signals, diagnostics, _classified = collect_project_descriptor_signals(
        descriptors=(
            _descriptor(associated, diagnostic=None),
            _descriptor(sibling),
        ),
        catalog=catalog,
        project_associations=(_assoc("acme/proj-api"),),
    )
    assert signals == {}
    assert ("github", "repo", "acme/proj-api") not in diagnostics


def test_scan_skips_jira_key_prefix_collision() -> None:
    proj = SourceReference("acme.atlassian.net/PROJ:PROJ-9", "jira")
    projx = SourceReference("acme.atlassian.net/PROJX:PROJX-9", "jira")
    catalog: DocumentCatalog = _Catalog(
        {
            proj: _doc(proj, connector_id="jira"),
            projx: _doc(projx, connector_id="jira"),
        }
    )
    signals, diagnostics, _classified = collect_project_descriptor_signals(
        descriptors=(_descriptor(projx),),
        catalog=catalog,
        project_associations=(
            _assoc("PROJ", connector="jira", kind="project_key"),
        ),
    )
    assert signals == {}
    assert ("jira", "project_key", "PROJ") not in diagnostics


def test_scan_matches_exact_jira_project_key() -> None:
    proj = SourceReference("acme.atlassian.net/PROJ:PROJ-9", "jira")
    catalog: DocumentCatalog = _Catalog(
        {proj: _doc(proj, connector_id="jira")}
    )
    signals, diagnostics, _classified = collect_project_descriptor_signals(
        descriptors=(_descriptor(proj),),
        catalog=catalog,
        project_associations=(
            _assoc("PROJ", connector="jira", kind="project_key"),
        ),
    )
    assert signals["api_contract"].has_unsupported is True
    assert diagnostics[("jira", "project_key", "PROJ")] == "unsupported"


def test_scan_matches_drive_file_by_exact_id() -> None:
    file_ref = SourceReference("drive-file-abc", "google_drive")
    catalog: DocumentCatalog = _Catalog(
        {file_ref: _doc(file_ref, connector_id="drive")}
    )
    signals, diagnostics, _classified = collect_project_descriptor_signals(
        descriptors=(_descriptor(file_ref),),
        catalog=catalog,
        project_associations=(
            _assoc("drive-file-abc", connector="drive", kind="drive_file"),
        ),
    )
    assert signals["api_contract"].has_unsupported is True
    assert diagnostics[("drive", "drive_file", "drive-file-abc")] == "unsupported"


def test_scan_drive_folder_uses_resolvers() -> None:
    file_ref = SourceReference("drive-file-abc", "google_drive")
    doc = _doc(file_ref, connector_id="drive")
    stamp = datetime(2024, 1, 1, tzinfo=UTC)

    class _Identities:
        def for_connection(self, connector_id: str):
            from domain.knowledge import SourceIdentity

            return (
                SourceIdentity(
                    reference=file_ref,
                    connector_id=connector_id,
                    scope="gdrive:root:folder-1",
                    external_id="gdrive:file:drive-file-abc",
                    locator="openapi.yaml",
                    state="active",
                    first_seen_at=stamp,
                    last_seen_at=stamp,
                    removed_at=None,
                ),
            )

    catalog: DocumentCatalog = _Catalog({file_ref: doc})
    resolvers = {
        "github": GitHubSourceScopeResolver(),
        "jira": JiraSourceScopeResolver(),
        "google_drive": GoogleDriveSourceScopeResolver(
            identity_store=_Identities()
        ),
    }
    signals, diagnostics, classified = collect_project_descriptor_signals(
        descriptors=(_descriptor(file_ref),),
        catalog=catalog,
        project_associations=(
            _assoc("folder-1", connector="drive", kind="drive_folder"),
        ),
        scope_resolvers=resolvers,
    )
    assert signals["api_contract"].has_unsupported is True
    assert diagnostics[("drive", "drive_folder", "folder-1")] == "unsupported"
    assert ("drive", "drive_folder", "folder-1") in classified


def test_scan_skips_catalog_io_for_unrelated_cheap_misses() -> None:
    """Other projects' github files must not trigger catalog.get (#720)."""
    project_ref = SourceReference("acme/proj-api:openapi.yaml", "github")
    other_refs = [
        SourceReference(f"other/repo:file-{i}.yaml", "github") for i in range(50)
    ]
    gets: list[SourceReference] = []

    class _CountingCatalog(_Catalog):
        def get(self, reference: SourceReference):
            gets.append(reference)
            return super().get(reference)

    catalog: DocumentCatalog = _CountingCatalog(
        {
            project_ref: _doc(project_ref),
            **{ref: _doc(ref) for ref in other_refs},
        }
    )
    resolvers = {
        "github": GitHubSourceScopeResolver(),
        "jira": JiraSourceScopeResolver(),
        "google_drive": GoogleDriveSourceScopeResolver(),
    }
    signals, _diagnostics, _classified = collect_project_descriptor_signals(
        descriptors=(_descriptor(project_ref), *(_descriptor(ref) for ref in other_refs)),
        catalog=catalog,
        project_associations=(_assoc("acme/proj-api"),),
        scope_resolvers=resolvers,
    )
    assert signals["api_contract"].has_unsupported is True
    assert gets == [project_ref]


def test_scan_drive_folder_loads_identities_once() -> None:
    file_refs = [
        SourceReference(f"drive-file-{i}", "google_drive") for i in range(20)
    ]
    stamp = datetime(2024, 1, 1, tzinfo=UTC)
    calls: list[str] = []

    class _Identities:
        def for_connection(self, connector_id: str):
            from domain.knowledge import SourceIdentity

            calls.append(connector_id)
            return tuple(
                SourceIdentity(
                    reference=ref,
                    connector_id=connector_id,
                    scope="gdrive:root:folder-1",
                    external_id=f"gdrive:file:{ref.source_id}",
                    locator=f"{ref.source_id}.yaml",
                    state="active",
                    first_seen_at=stamp,
                    last_seen_at=stamp,
                    removed_at=None,
                )
                for ref in file_refs
            )

    catalog: DocumentCatalog = _Catalog(
        {ref: _doc(ref, connector_id="drive") for ref in file_refs}
    )
    resolvers = {
        "google_drive": GoogleDriveSourceScopeResolver(identity_store=_Identities()),
    }
    signals, diagnostics, _classified = collect_project_descriptor_signals(
        descriptors=tuple(_descriptor(ref) for ref in file_refs),
        catalog=catalog,
        project_associations=(
            _assoc("folder-1", connector="drive", kind="drive_folder"),
        ),
        scope_resolvers=resolvers,
    )
    assert signals["api_contract"].has_unsupported is True
    assert diagnostics[("drive", "drive_folder", "folder-1")] == "unsupported"
    assert calls == ["drive"]


def test_scan_respects_descriptor_cap_with_round_robin() -> None:
    github_refs = [
        SourceReference(f"acme/proj-api:file-{i}.yaml", "github") for i in range(5)
    ]
    jira_ref = SourceReference("acme.atlassian.net/PROJ:PROJ-1", "jira")
    refs = [*github_refs, jira_ref]
    descriptors = tuple(_descriptor(ref) for ref in refs)
    catalog: DocumentCatalog = _Catalog(
        {
            **{ref: _doc(ref) for ref in github_refs},
            jira_ref: _doc(jira_ref, connector_id="jira"),
        }
    )
    _signals, diagnostics, _classified = collect_project_descriptor_signals(
        descriptors=descriptors,
        catalog=catalog,
        project_associations=(
            _assoc("acme/proj-api"),
            _assoc("PROJ", connector="jira", kind="project_key"),
        ),
        max_descriptors=2,
    )
    assert diagnostics.get(("github", "repo", "acme/proj-api")) in {
        "unsupported",
        "scan_truncated",
    }
    assert diagnostics.get(("jira", "project_key", "PROJ")) in {
        "unsupported",
        "scan_truncated",
    }
