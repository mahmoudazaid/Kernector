"""Build workspace-bound project use cases from settings.

The project tables live in the catalog database. No ``AssociationEvidenceSource``
is wired: no production source supplies authoritative association evidence yet.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from application.errors import ConfigurationError
from application.project.associations import (
    AssociateSource,
    ConfirmAssociation,
    RemoveAssociation,
)
from application.project.components import ResolveComponentsForSource
from application.project.coverage import ProjectContextCoverage
from application.project.projects import CreateProject, GetProject, ListProjects
from application.project.resolve import ResolveProjectsForSource
from composition.project.connectors import ConfiguredConnectorScopeKinds
from composition.project.vocabulary import build_context_vocabulary
from domain.knowledge import SourceType
from domain.project.models import ComponentResolutionStatus
from domain.project.ports import SourceScopeResolver
from infrastructure.config import Settings
from infrastructure.connectors.google_drive.project_scope import (
    GoogleDriveSourceScopeResolver,
)
from infrastructure.connectors.github.project_scope import GitHubSourceScopeResolver
from infrastructure.connectors.jira.project_scope import JiraSourceScopeResolver
from infrastructure.project.sql_store import SqlProjectStore


@dataclass(frozen=True, slots=True)
class ProjectUseCases:
    """Use cases bound to one workspace's project store."""

    create: CreateProject
    list: ListProjects
    get: GetProject
    associate: AssociateSource
    confirm: ConfirmAssociation
    remove: RemoveAssociation
    coverage: ProjectContextCoverage


def build_scope_resolvers(*, drive_identity_store=None) -> Mapping[str, SourceScopeResolver]:
    """Return connector scope resolvers keyed by catalog ``source_type``."""
    return {
        str(SourceType.GITHUB): GitHubSourceScopeResolver(),
        str(SourceType.JIRA): JiraSourceScopeResolver(),
        str(SourceType.GOOGLE_DRIVE): GoogleDriveSourceScopeResolver(
            identity_store=drive_identity_store
        ),
    }


def component_forming_kinds(
    resolvers: Mapping[str, SourceScopeResolver],
) -> frozenset[str]:
    """Union of the scope kinds connectors declare component-forming."""
    return frozenset().union(
        *(resolver.component_forming_scope_kinds for resolver in resolvers.values())
    )


def build_project_store(
    settings: Settings, *, workspace_id: str | None = None
) -> SqlProjectStore:
    """Return the project store bound to a trusted workspace.

    When *workspace_id* is omitted, uses ``DOCUMENT_CATALOG_WORKSPACE_ID``.
    """
    from composition.container import _require_workspace_id
    from infrastructure.catalog.workspace import parse_workspace_id, WORKSPACE_ID_CONTRACT

    path = settings.document_catalog.sql_path
    if path is None:
        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is blank; unset it to use the "
            "data/catalog/catalog.sqlite default"
        )
    if workspace_id is not None:
        try:
            bound = parse_workspace_id(workspace_id)
        except ValueError as error:
            raise ConfigurationError(f"workspace_id {error}") from error
        if bound is None:
            raise ConfigurationError(
                f"workspace_id is required; it {WORKSPACE_ID_CONTRACT}"
            )
    else:
        bound = _require_workspace_id(settings)
    return SqlProjectStore(path, bound)


def build_project_use_cases(
    settings: Settings, *, workspace_id: str | None = None
) -> ProjectUseCases:
    """Wire the project use cases for HTTP and MCP."""
    from application.artifact.components import RefreshArtifactComponents
    from application.project.resolve import scope_token, sources_for_scope
    from composition.artifact.container import build_artifact_index
    from composition.container import (
        _require_workspace_id,
        build_document_catalog,
        build_source_identity_store,
    )
    from composition.relationship.container import (
        build_reconcile_project_relationships,
    )
    from domain.project.models import SourceScope

    store = build_project_store(settings, workspace_id=workspace_id)
    bound = (
        workspace_id
        if workspace_id is not None
        else _require_workspace_id(settings)
    )
    vocabulary = build_context_vocabulary(settings)
    resolvers = build_scope_resolvers(
        drive_identity_store=build_source_identity_store(settings)
    )
    connectors = ConfiguredConnectorScopeKinds(
        settings, resolvers, workspace_id=bound
    )
    kinds = component_forming_kinds(resolvers)
    catalog = (
        build_document_catalog(settings)
        if workspace_id is None
        else build_document_catalog(settings, workspace_id=workspace_id)
    )
    reconcile = build_reconcile_project_relationships(
        settings, workspace_id=workspace_id
    )
    resolve_components = build_resolve_components_for_source(
        settings, workspace_id=workspace_id
    )

    def component_ids_for(reference):
        ids: list[str] = []
        for resolution in resolve_components.execute(reference):
            if resolution.status is ComponentResolutionStatus.RESOLVED:
                ids.extend(resolution.component_ids)
        return tuple(ids)

    refresh = RefreshArtifactComponents(
        build_artifact_index(settings, workspace_id=workspace_id),
        component_ids_for=component_ids_for,
    )

    def after_confirm(project_id: str, scope: SourceScope) -> None:
        token = scope_token(scope)
        sources = sources_for_scope(catalog, scope, resolvers)
        reconcile.on_association_confirmed(
            project_id, sources, scope_token=token
        )
        for reference in sources:
            refresh.execute(reference)

    def after_remove(project_id: str, scope: SourceScope) -> None:
        token = scope_token(scope)
        sources = sources_for_scope(catalog, scope, resolvers)
        reconcile.on_association_removed(
            project_id, sources, scope_token=token
        )
        for reference in sources:
            refresh.execute(reference)

    return ProjectUseCases(
        create=CreateProject(store=store),
        list=ListProjects(store=store),
        get=GetProject(store=store, vocabulary=vocabulary),
        associate=AssociateSource(
            store=store,
            vocabulary=vocabulary,
            connectors=connectors,
            component_forming_kinds=kinds,
        ),
        confirm=ConfirmAssociation(
            store=store,
            vocabulary=vocabulary,
            connectors=connectors,
            component_forming_kinds=kinds,
            after_confirm=after_confirm,
        ),
        remove=RemoveAssociation(store=store, after_remove=after_remove),
        coverage=ProjectContextCoverage(store=store, vocabulary=vocabulary),
    )


def build_resolve_projects_for_source(
    settings: Settings, *, workspace_id: str | None = None
) -> ResolveProjectsForSource:
    """Wire document-to-project resolution over the catalog."""
    from composition.container import build_document_catalog
    from composition.container import build_source_identity_store

    if workspace_id is None:
        catalog = build_document_catalog(settings)
    else:
        catalog = build_document_catalog(settings, workspace_id=workspace_id)
    return ResolveProjectsForSource(
        store=build_project_store(settings, workspace_id=workspace_id),
        catalog=catalog,
        resolvers=build_scope_resolvers(
            drive_identity_store=build_source_identity_store(settings)
        ),
    )


def build_resolve_components_for_source(
    settings: Settings,
    *,
    workspace_id: str | None = None,
) -> ResolveComponentsForSource:
    """Wire document-to-component resolution over the catalog."""
    from composition.container import build_document_catalog
    from composition.container import build_source_identity_store

    if workspace_id is None:
        catalog = build_document_catalog(settings)
    else:
        catalog = build_document_catalog(settings, workspace_id=workspace_id)
    return ResolveComponentsForSource(
        store=build_project_store(settings, workspace_id=workspace_id),
        catalog=catalog,
        resolvers=build_scope_resolvers(
            drive_identity_store=build_source_identity_store(settings)
        ),
    )
