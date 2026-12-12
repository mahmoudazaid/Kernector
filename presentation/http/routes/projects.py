"""HTTP routes for project identity and source associations (#372 / #447 / #456)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Response

from application.project.associations import (
    AssociateSourceRequest,
    ConfirmAssociationRequest,
    RemoveAssociationRequest,
)
from application.project.projects import CreateProjectRequest
from composition.auth import build_auth_store
from composition.auth.authorization import is_active_system_admin
from composition.auth.project_permission import (
    may_access_project,
    may_manage_workspace_projects,
)
from domain.auth.authorization import AuthorizationPolicy, RoleAssignments
from domain.project.access import ProjectAccessCaller, ProjectAccessPolicy
from domain.project.models import SourceScope
from presentation.http.audit_bridge import emit_workspace_audit
from presentation.http.deps import (
    AuthorizationPolicyDep,
    ListArtifactRelationshipsDep,
    ProjectAccessPolicyDep,
    ProjectUseCasesDep,
    RoleAssignmentsDep,
    TrustedCallerDep,
    get_settings,
)
from presentation.http.errors import problem_responses
from presentation.http.schemas import (
    AssociateSourceBody,
    ConfirmAssociationBody,
    CreateProjectBody,
    ProjectAssociationResponse,
    ProjectDetailResponse,
    ProjectResponse,
    RelationshipResponse,
    project_association_response,
    project_detail_response,
    project_response,
    relationship_response,
)

router = APIRouter(prefix="/api/v1", tags=["projects"])

OPERATOR_ACTOR = "operator"


def _require_project_permission(
    caller: ProjectAccessCaller,
    access_policy: ProjectAccessPolicy,
    authz_policy: AuthorizationPolicy,
    assignments: RoleAssignments,
    project_id: str,
    permission: str,
) -> None:
    """Fail closed with sanitized 404 when isolation or RBAC denies."""
    if not may_access_project(
        access_policy=access_policy,
        authz_policy=authz_policy,
        assignments=assignments,
        caller=caller,
        project_id=project_id,
        permission=permission,
    ):
        in_trusted = access_policy.can_read(caller, project_id)
        emit_workspace_audit(
            get_settings(),
            caller,
            action="project.deny",
            resource_kind="project",
            resource_id=project_id,
            outcome="denied",
            resource_in_trusted_workspace=in_trusted,
        )
        raise HTTPException(status_code=404, detail="Not found.")


@router.post(
    "/projects",
    status_code=201,
    responses=problem_responses(401, 403, 409, 422, 500),
)
def create_project(
    body: CreateProjectBody,
    caller: TrustedCallerDep,
    use_cases: ProjectUseCasesDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
) -> ProjectResponse:
    """Create a project in the trusted workspace and grant the caller access."""
    if not may_manage_workspace_projects(
        authz_policy=authz_policy,  # type: ignore[arg-type]
        assignments=assignments,  # type: ignore[arg-type]
        workspace_id=caller.workspace_id,
    ):
        emit_workspace_audit(
            get_settings(),
            caller,
            action="authz.deny",
            resource_kind="workspace",
            resource_id=caller.workspace_id,
            outcome="denied",
            resource_in_trusted_workspace=True,
        )
        raise HTTPException(status_code=403, detail="Forbidden.")
    project = use_cases.create.execute(
        CreateProjectRequest(name=body.name, slug=body.slug)
    )
    store = build_auth_store(get_settings())
    # System Admin isolation bypass does not require a grant row (#509). Skip
    # grant only when the admin has no active membership; member-admins still
    # receive a grant so demotion does not strand them (#707 review).
    user_id = caller.principal.user_id
    membership = store.get_membership(user_id, caller.workspace_id)
    admin_without_membership = is_active_system_admin(store, user_id) and (
        membership is None or membership.status != "active"
    )
    if not admin_without_membership:
        store.grant_project(user_id, caller.workspace_id, project.project_id)
    return project_response(project)


@router.get(
    "/projects",
    responses=problem_responses(401, 403, 500),
)
def list_projects(
    caller: TrustedCallerDep,
    policy: ProjectAccessPolicyDep,
    use_cases: ProjectUseCasesDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
) -> list[ProjectResponse]:
    """List projects the trusted caller may read in the bound workspace."""
    results: list[ProjectResponse] = []
    for item in use_cases.list.execute():
        project_id = item.project.project_id
        if may_access_project(
            access_policy=policy,  # type: ignore[arg-type]
            authz_policy=authz_policy,  # type: ignore[arg-type]
            assignments=assignments,  # type: ignore[arg-type]
            caller=caller,
            project_id=project_id,
            permission="project.read",
        ):
            results.append(project_response(item.project))
    return results


@router.get(
    "/projects/{project_id}",
    responses=problem_responses(401, 403, 404, 422, 500),
)
def get_project(
    project_id: str,
    caller: TrustedCallerDep,
    policy: ProjectAccessPolicyDep,
    use_cases: ProjectUseCasesDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
) -> ProjectDetailResponse:
    """Return a project with its associations and components."""
    _require_project_permission(
        caller,
        policy,  # type: ignore[arg-type]
        authz_policy,  # type: ignore[arg-type]
        assignments,  # type: ignore[arg-type]
        project_id,
        "project.read",
    )
    return project_detail_response(use_cases.get.execute(project_id))


@router.post(
    "/projects/{project_id}/sources",
    status_code=201,
    responses=problem_responses(401, 403, 404, 409, 422, 500),
)
def associate_source(
    project_id: str,
    body: AssociateSourceBody,
    caller: TrustedCallerDep,
    policy: ProjectAccessPolicyDep,
    use_cases: ProjectUseCasesDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
) -> ProjectAssociationResponse:
    """Explicitly associate a connector scope with the project."""
    _require_project_permission(
        caller,
        policy,  # type: ignore[arg-type]
        authz_policy,  # type: ignore[arg-type]
        assignments,  # type: ignore[arg-type]
        project_id,
        "project.write",
    )
    association = use_cases.associate.execute(
        AssociateSourceRequest(
            project_id=project_id,
            scope=SourceScope(body.connector_id, body.scope_kind, body.scope_value),
            roles=tuple(body.roles),
            created_by=OPERATOR_ACTOR,
            acknowledged_shared_with=frozenset(body.acknowledged_shared_with),
        )
    )
    return project_association_response(association)


@router.post(
    "/projects/{project_id}/sources/confirm",
    responses=problem_responses(401, 403, 404, 409, 422, 500),
)
def confirm_association(
    project_id: str,
    body: ConfirmAssociationBody,
    caller: TrustedCallerDep,
    policy: ProjectAccessPolicyDep,
    use_cases: ProjectUseCasesDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
) -> ProjectAssociationResponse:
    """Confirm a suggested or rejected association."""
    _require_project_permission(
        caller,
        policy,  # type: ignore[arg-type]
        authz_policy,  # type: ignore[arg-type]
        assignments,  # type: ignore[arg-type]
        project_id,
        "project.write",
    )
    association = use_cases.confirm.execute(
        ConfirmAssociationRequest(
            project_id=project_id,
            scope=SourceScope(body.connector_id, body.scope_kind, body.scope_value),
            expected_version=body.expected_version,
            roles=None if body.roles is None else tuple(body.roles),
            acknowledged_shared_with=frozenset(body.acknowledged_shared_with),
        )
    )
    return project_association_response(association)


@router.delete(
    "/projects/{project_id}/sources",
    status_code=204,
    responses=problem_responses(401, 403, 404, 409, 422, 500),
)
def remove_association(
    project_id: str,
    caller: TrustedCallerDep,
    policy: ProjectAccessPolicyDep,
    use_cases: ProjectUseCasesDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    connector_id: str = Query(min_length=1, max_length=512),
    scope_kind: str = Query(min_length=1, max_length=64),
    scope_value: str = Query(min_length=1, max_length=512),
    expected_version: int = Query(ge=1),
) -> Response:
    """Remove an association; resolution excludes it immediately."""
    _require_project_permission(
        caller,
        policy,  # type: ignore[arg-type]
        authz_policy,  # type: ignore[arg-type]
        assignments,  # type: ignore[arg-type]
        project_id,
        "project.write",
    )
    use_cases.remove.execute(
        RemoveAssociationRequest(
            project_id=project_id,
            scope=SourceScope(connector_id, scope_kind, scope_value),
            expected_version=expected_version,
        )
    )
    return Response(status_code=204)


@router.get(
    "/projects/{project_id}/artifacts/{key:path}/relationships",
    responses=problem_responses(401, 403, 404, 422, 500),
)
def list_artifact_relationships(
    project_id: str,
    key: str,
    caller: TrustedCallerDep,
    policy: ProjectAccessPolicyDep,
    list_relationships: ListArtifactRelationshipsDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    origin: str | None = Query(default=None),
    verification: str | None = Query(default=None),
    freshness: str | None = Query(default=None),
    needs_reconfirmation: bool | None = Query(default=None),
    verified_current: bool | None = Query(
        default=None,
        description=(
            "When true, keep only verification=verified, freshness=current, "
            "needs_reconfirmation=false (#376)."
        ),
    ),
) -> list[RelationshipResponse]:
    """List evidence-backed relationships for an artifact key in a project."""
    _require_project_permission(
        caller,
        policy,  # type: ignore[arg-type]
        authz_policy,  # type: ignore[arg-type]
        assignments,  # type: ignore[arg-type]
        project_id,
        "project.read",
    )
    filters = {
        name: value
        for name, value in (
            ("origin", origin),
            ("verification", verification),
            ("freshness", freshness),
        )
        if value is not None
    }
    if needs_reconfirmation is not None:
        filters["needs_reconfirmation"] = (
            "true" if needs_reconfirmation else "false"
        )
    if verified_current:
        filters["verified_current"] = "true"
    views = list_relationships.execute(
        project_id, key, filters=filters or None
    )
    return [relationship_response(view) for view in views]
