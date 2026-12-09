"""Build artifact index, extractors, lookup, and sync hooks (#373)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from application.artifact.lookup import LookupArtifacts
from application.artifact.sync import SyncArtifactDescriptors
from application.errors import ConfigurationError
from domain.artifact.models import ArtifactDescriptor
from domain.artifact.ports import ArtifactDescriptorExtractor
from domain.knowledge import SourceDocument, SourceReference
from domain.project.models import ComponentResolutionStatus
from infrastructure.artifact.sql_index import SqlArtifactIndex
from infrastructure.catalog.sql_catalog import SqlDocumentCatalog
from infrastructure.connectors.document_artifact_extractor import (
    DocumentArtifactDescriptorExtractor,
)
from infrastructure.connectors.github.artifact_extractor import (
    GitHubArtifactDescriptorExtractor,
)
from infrastructure.connectors.jira.artifact_extractor import (
    JiraArtifactDescriptorExtractor,
)
from infrastructure.config import Settings
from composition.project.container import (
    build_resolve_components_for_source,
    build_resolve_projects_for_source,
)


def _require_catalog_sql_path(settings: Settings) -> Path:
    path = settings.document_catalog.sql_path
    if path is None:
        raise ConfigurationError(
            "DOCUMENT_CATALOG_SQL_PATH is blank; unset it to use the "
            "data/catalog/catalog.sqlite default"
        )
    return path


class CompositeArtifactDescriptorExtractor:
    """Try connector-specific extractors in order; first hit wins."""

    def __init__(self, extractors: tuple[ArtifactDescriptorExtractor, ...]) -> None:
        self._extractors = extractors

    def describe(self, document: SourceDocument) -> ArtifactDescriptor | None:
        for extractor in self._extractors:
            descriptor = extractor.describe(document)
            if descriptor is not None:
                return descriptor
        return None


def build_artifact_index(
    settings: Settings, *, workspace_id: str | None = None
) -> SqlArtifactIndex:
    from composition.container import _require_workspace_id
    from infrastructure.catalog.workspace import parse_workspace_id, WORKSPACE_ID_CONTRACT
    from application.errors import ConfigurationError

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
    return SqlArtifactIndex(
        _require_catalog_sql_path(settings),
        bound,
    )


def build_artifact_extractor() -> CompositeArtifactDescriptorExtractor:
    return CompositeArtifactDescriptorExtractor(
        (
            JiraArtifactDescriptorExtractor(),
            GitHubArtifactDescriptorExtractor(),
            DocumentArtifactDescriptorExtractor(),
        )
    )


def build_lookup_artifacts(
    settings: Settings, *, workspace_id: str | None = None
) -> LookupArtifacts:
    from composition.container import _require_workspace_id

    bound = (
        workspace_id
        if workspace_id is not None
        else _require_workspace_id(settings)
    )
    catalog = SqlDocumentCatalog(_require_catalog_sql_path(settings), bound)
    resolve = build_resolve_projects_for_source(settings, workspace_id=workspace_id)
    return LookupArtifacts(
        build_artifact_index(settings, workspace_id=workspace_id),
        catalog,
        project_ids_for=resolve.execute,
    )


def remove_artifact_descriptors(
    settings: Settings,
    references: Sequence[SourceReference],
    *,
    workspace_id: str | None = None,
) -> None:
    """Drop descriptors for purged catalog sources."""
    if not references:
        return
    index = build_artifact_index(settings, workspace_id=workspace_id)
    from composition.relationship.container import build_relationship_store

    store = build_relationship_store(settings, workspace_id=workspace_id)
    for reference in references:
        index.remove(reference)
        store.clear_record_watermark(reference)


def build_artifact_sync(
    settings: Settings, *, workspace_id: str | None = None
) -> SyncArtifactDescriptors:
    resolve_components = build_resolve_components_for_source(
        settings, workspace_id=workspace_id
    )

    def component_ids_for(reference: SourceReference) -> tuple[str, ...]:
        ids: list[str] = []
        for resolution in resolve_components.execute(reference):
            if resolution.status is ComponentResolutionStatus.RESOLVED:
                ids.extend(resolution.component_ids)
        return tuple(ids)

    classify = None
    rules: tuple = ()
    facts_for = None
    if "software-delivery" in settings.domain_tools.enabled_packs:
        from application.artifact.classify import classify_contexts
        from infrastructure.artifact.structural_facts import structural_facts_for
        from packs.software_delivery.project.classification_rules import (
            SOFTWARE_DELIVERY_CONTEXT_RULES,
        )

        classify = classify_contexts
        rules = SOFTWARE_DELIVERY_CONTEXT_RULES
        facts_for = structural_facts_for

    from composition.relationship.container import (
        build_reconcile_project_relationships,
        build_relationship_recorders,
    )

    return SyncArtifactDescriptors(
        build_artifact_extractor(),
        build_artifact_index(settings, workspace_id=workspace_id),
        classify=classify,
        rules=rules,
        facts_for=facts_for,
        component_ids_for=component_ids_for,
        relationships=build_relationship_recorders(
            settings, workspace_id=workspace_id
        ),
        reconcile=build_reconcile_project_relationships(
            settings, workspace_id=workspace_id
        ),
    )
