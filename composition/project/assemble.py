"""Composition wiring for AssembleProjectContext (#673 / #676)."""

from __future__ import annotations

from application.project.assemble_context import (
    AssembleProjectContext,
    RetrieveKnowledgeProtocol,
)
from application.project.resolve import ResolveAssociationsForSource
from composition.artifact.container import (
    build_artifact_index,
    build_lookup_artifacts,
)
from composition.auth import (
    build_auth_store,
    build_authorization_policy,
    build_project_access_policy,
    load_role_assignments,
)
from composition.auth.project_permission import may_access_project
from composition.container import (
    build_chroma_vector_store,
    build_retrieve_knowledge,
    build_source_identity_store,
    load_runtime_settings,
    _require_workspace_id,
)
from composition.project.container import (
    build_project_store,
    build_resolve_components_for_source,
    build_scope_resolvers,
)
from composition.project.selection_policies import (
    build_context_selection_policy_registry,
)
from composition.project.sync_status import UnknownSyncStatusAdapter
from composition.project.vocabulary import build_context_vocabulary
from composition.relationship.container import (
    build_list_artifact_relationships,
    build_relationship_store,
)
from domain.knowledge import SourceReference
from domain.project.access import ProjectAccessCaller
from domain.project.models import (
    ComponentResolutionStatus,
    ProjectComponent,
    SourceAssociation,
)
from domain.relationship.models import Relationship
from infrastructure.catalog.sql_catalog import SqlDocumentCatalog
from infrastructure.config import Settings
from infrastructure.project.token_counter import CharacterTokenCounter


def build_assemble_project_context(
    settings: Settings | None = None,
    *,
    workspace_id: str | None = None,
    retrieve: RetrieveKnowledgeProtocol | None = None,
    memory=None,
    sync_status=None,
) -> AssembleProjectContext:
    """Wire AssembleProjectContext with one shared policy and workspace binding.

    When *retrieve* is omitted, builds ``RetrieveKnowledge`` once (A5). Callers
    that already hold a retriever pass it in so composition does not build a
    second instance for the same request.
    """
    resolved = settings if settings is not None else load_runtime_settings()
    bound = (
        workspace_id
        if workspace_id is not None
        else _require_workspace_id(resolved)
    )
    access_policy = build_project_access_policy(
        resolved, workspace_id=bound
    )
    authz_policy = build_authorization_policy()
    auth_store = build_auth_store(resolved)

    def read_check(caller: ProjectAccessCaller, project_id: str) -> bool:
        assignments = load_role_assignments(auth_store, caller.principal.user_id)
        return may_access_project(
            access_policy=access_policy,
            authz_policy=authz_policy,
            assignments=assignments,
            caller=caller,
            project_id=project_id,
            permission="project.read",
        )

    lookup = build_lookup_artifacts(resolved, workspace_id=bound)
    list_relationships = build_list_artifact_relationships(
        resolved, workspace_id=bound
    )
    index = build_artifact_index(resolved, workspace_id=bound)
    catalog = SqlDocumentCatalog(
        resolved.document_catalog.sql_path,  # type: ignore[arg-type]
        bound,
    )
    project_store = build_project_store(resolved, workspace_id=bound)
    scope_resolvers = build_scope_resolvers(
        drive_identity_store=build_source_identity_store(
            resolved, workspace_id=bound
        )
    )
    associations = ResolveAssociationsForSource(
        store=project_store,
        catalog=catalog,
        resolvers=scope_resolvers,
    )

    def associations_for_project(project_id: str) -> tuple[SourceAssociation, ...]:
        with project_store.read() as tx:
            return tx.associations.for_project(project_id)

    relationship_store = build_relationship_store(resolved, workspace_id=bound)
    resolve_components = build_resolve_components_for_source(
        resolved, workspace_id=bound
    )

    def list_project_relationships(project_id: str) -> tuple[Relationship, ...]:
        return relationship_store.list_for_project(project_id)

    def components_for_project(project_id: str) -> tuple[ProjectComponent, ...]:
        with project_store.read() as tx:
            return tx.components.for_project(project_id)

    def component_ids_for(reference: SourceReference) -> tuple[str, ...]:
        ids: list[str] = []
        for resolution in resolve_components.execute(reference):
            if resolution.status is ComponentResolutionStatus.RESOLVED:
                ids.extend(resolution.component_ids)
        return tuple(ids)

    if retrieve is None:
        retrieve = build_retrieve_knowledge(resolved, workspace_id=bound)
    chunk_reader = build_chroma_vector_store(resolved, workspace_id=bound)
    policies = build_context_selection_policy_registry(resolved)
    vocabulary = build_context_vocabulary(resolved)
    sync = sync_status if sync_status is not None else UnknownSyncStatusAdapter()

    return AssembleProjectContext(
        read_check=read_check,
        lookup=lookup,
        list_relationships=list_relationships,
        retrieve=retrieve,
        token_counter=CharacterTokenCounter(),
        index=index,
        catalog=catalog,
        chunk_reader=chunk_reader,
        associations_for=associations.execute,
        associations_for_project=associations_for_project,
        vocabulary=vocabulary,
        sync_status=sync,
        memory=memory,
        max_input_length=resolved.max_input_length,
        policies=policies,
        scope_resolvers=scope_resolvers,
        list_project_relationships=list_project_relationships,
        components_for_project=components_for_project,
        component_ids_for=component_ids_for,
    )
