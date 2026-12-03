"""Custom roles and scoped permission grant HTTP foundation (#538)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field

from composition.auth import build_auth_store, require_csrf
from composition.auth.rbac_mutations import build_rbac_mutations
from domain.auth.authorization import AssignmentScope, AuthScope
from domain.auth.grant_mutations import (
    GrantMutationDenied,
    RbacConflictError,
    RoleInUse,
)
from domain.auth.models import CustomRole, PermissionGrant
from presentation.http.auth_session import CSRF_HEADER, with_no_store
from presentation.http.deps import (
    AuthenticatedSessionDep,
    TrustedCallerDep,
    get_settings,
)
from presentation.http.errors import problem_responses

system_router = APIRouter(prefix="/api/v1/system/rbac", tags=["system-rbac"])
workspace_router = APIRouter(prefix="/api/v1/workspace/rbac", tags=["workspace-rbac"])


class CustomRoleBody(BaseModel):
    model_config = {"extra": "forbid"}

    name: str = Field(min_length=1, max_length=128)
    permissions: list[str] = Field(min_length=1)


class UpdateCustomRoleBody(BaseModel):
    model_config = {"extra": "forbid"}

    name: str | None = Field(default=None, min_length=1, max_length=128)
    permissions: list[str] | None = Field(default=None, min_length=1)


class AssignCustomRoleBody(BaseModel):
    model_config = {"extra": "forbid"}

    user_id: str = Field(min_length=1)


class PermissionGrantBody(BaseModel):
    model_config = {"extra": "forbid"}

    user_id: str = Field(min_length=1)
    permission: str = Field(min_length=1)


class PermissionGrantDeleteBody(BaseModel):
    model_config = {"extra": "forbid"}

    user_id: str = Field(min_length=1)
    permission: str = Field(min_length=1)


class CustomRoleResponse(BaseModel):
    role_id: str
    name: str
    scope_kind: Literal["system", "workspace"]
    workspace_id: str | None = None
    permissions: list[str]
    created_at: str
    updated_at: str


class PermissionGrantResponse(BaseModel):
    principal_id: str
    permission: str
    scope_kind: Literal["system", "workspace"]
    workspace_id: str | None = None
    granted_at: str


class PermissionSourceResponse(BaseModel):
    type: Literal["fixed_role", "custom_role", "direct_grant"]
    id: str
    name: str | None = None
    scope: dict[str, object]


class EffectivePermissionResponse(BaseModel):
    permission: str
    sources: list[PermissionSourceResponse]


class RoleAssignmentResponse(BaseModel):
    user_id: str
    username: str
    assigned_at: str


def _role_response(role: CustomRole) -> CustomRoleResponse:
    return CustomRoleResponse(
        role_id=role.role_id,
        name=role.name,
        scope_kind=role.scope_kind,
        workspace_id=role.workspace_id,
        permissions=list(role.permissions),
        created_at=role.created_at,
        updated_at=role.updated_at,
    )


def _grant_response(grant: PermissionGrant) -> PermissionGrantResponse:
    return PermissionGrantResponse(
        principal_id=grant.principal_id,
        permission=grant.permission,
        scope_kind=grant.scope_kind,
        workspace_id=grant.workspace_id,
        granted_at=grant.granted_at,
    )


def _require_csrf(session, token: str | None) -> None:
    if not require_csrf(token, session.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF validation failed")


def _map_error(error: Exception) -> HTTPException:
    if isinstance(error, GrantMutationDenied):
        return HTTPException(status_code=403, detail="Forbidden.")
    if isinstance(error, RoleInUse):
        return HTTPException(status_code=409, detail="role_in_use")
    if isinstance(error, RbacConflictError):
        return HTTPException(status_code=409, detail="conflict")
    if isinstance(error, LookupError):
        return HTTPException(status_code=404, detail="Not found.")
    return HTTPException(status_code=500, detail="Operational error.")


def _uc():
    settings = get_settings()
    return build_rbac_mutations(build_auth_store(settings))


# --- System routes ---


@system_router.get(
    "/custom-roles",
    response_model=list[CustomRoleResponse],
    responses=problem_responses(401, 403, 500),
)
def list_system_custom_roles(
    session: AuthenticatedSessionDep,
    response: Response,
) -> list[CustomRoleResponse]:
    with_no_store(response)
    try:
        roles = _uc().list_custom_roles(
            actor_user_id=session.principal.user_id,
            scope=AssignmentScope.system(),
        )
    except Exception as error:
        raise _map_error(error) from error
    return [_role_response(role) for role in roles]


@system_router.post(
    "/custom-roles",
    response_model=CustomRoleResponse,
    status_code=201,
    responses=problem_responses(401, 403, 409, 422, 500),
)
def create_system_custom_role(
    body: CustomRoleBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> CustomRoleResponse:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        role = _uc().create_custom_role(
            actor_user_id=session.principal.user_id,
            scope=AssignmentScope.system(),
            name=body.name,
            permissions=tuple(body.permissions),
        )
    except Exception as error:
        raise _map_error(error) from error
    return _role_response(role)


@system_router.patch(
    "/custom-roles/{role_id}",
    response_model=CustomRoleResponse,
    responses=problem_responses(401, 403, 404, 409, 422, 500),
)
def update_system_custom_role(
    role_id: str,
    body: UpdateCustomRoleBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> CustomRoleResponse:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        role = _uc().update_custom_role(
            actor_user_id=session.principal.user_id,
            role_id=role_id,
            name=body.name,
            permissions=tuple(body.permissions) if body.permissions is not None else None,
            expected_scope=AssignmentScope.system(),
        )
    except Exception as error:
        raise _map_error(error) from error
    return _role_response(role)


@system_router.delete(
    "/custom-roles/{role_id}",
    status_code=204,
    responses=problem_responses(401, 403, 404, 409, 500),
)
def delete_system_custom_role(
    role_id: str,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> Response:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        _uc().delete_custom_role(
            actor_user_id=session.principal.user_id,
            role_id=role_id,
            expected_scope=AssignmentScope.system(),
        )
    except Exception as error:
        raise _map_error(error) from error
    return Response(status_code=204)


@system_router.get(
    "/custom-roles/{role_id}/assignments",
    response_model=list[RoleAssignmentResponse],
    responses=problem_responses(401, 403, 404, 500),
)
def list_system_custom_role_assignments(
    role_id: str,
    session: AuthenticatedSessionDep,
    response: Response,
) -> list[RoleAssignmentResponse]:
    with_no_store(response)
    try:
        rows = _uc().list_role_assignment_principals(
            actor_user_id=session.principal.user_id,
            role_id=role_id,
            expected_scope=AssignmentScope.system(),
        )
    except Exception as error:
        raise _map_error(error) from error
    return [
        RoleAssignmentResponse(
            user_id=user_id, username=username, assigned_at=assigned_at
        )
        for user_id, username, assigned_at in rows
    ]


@system_router.post(
    "/custom-roles/{role_id}/assignments",
    status_code=204,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def assign_system_custom_role(
    role_id: str,
    body: AssignCustomRoleBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> Response:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        _uc().assign_custom_role(
            actor_user_id=session.principal.user_id,
            role_id=role_id,
            target_user_id=body.user_id,
            expected_scope=AssignmentScope.system(),
        )
    except Exception as error:
        raise _map_error(error) from error
    return Response(status_code=204)


@system_router.delete(
    "/custom-roles/{role_id}/assignments/{user_id}",
    status_code=204,
    responses=problem_responses(401, 403, 404, 500),
)
def unassign_system_custom_role(
    role_id: str,
    user_id: str,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> Response:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        _uc().unassign_custom_role(
            actor_user_id=session.principal.user_id,
            role_id=role_id,
            target_user_id=user_id,
            expected_scope=AssignmentScope.system(),
        )
    except Exception as error:
        raise _map_error(error) from error
    return Response(status_code=204)


@system_router.post(
    "/permission-grants",
    response_model=PermissionGrantResponse,
    status_code=201,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def grant_system_permission(
    body: PermissionGrantBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> PermissionGrantResponse:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        grant = _uc().grant_permission(
            actor_user_id=session.principal.user_id,
            target_user_id=body.user_id,
            permission=body.permission,
            scope=AssignmentScope.system(),
        )
    except Exception as error:
        raise _map_error(error) from error
    return _grant_response(grant)


@system_router.delete(
    "/permission-grants",
    status_code=204,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def revoke_system_permission(
    body: PermissionGrantDeleteBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> Response:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        _uc().revoke_permission(
            actor_user_id=session.principal.user_id,
            target_user_id=body.user_id,
            permission=body.permission,
            scope=AssignmentScope.system(),
        )
    except Exception as error:
        raise _map_error(error) from error
    return Response(status_code=204)


@system_router.get(
    "/principals/{user_id}/effective-permissions",
    response_model=list[EffectivePermissionResponse],
    responses=problem_responses(401, 403, 404, 500),
)
def system_effective_permissions(
    user_id: str,
    session: AuthenticatedSessionDep,
    response: Response,
) -> list[EffectivePermissionResponse]:
    with_no_store(response)
    try:
        views = _uc().effective_permissions(
            actor_user_id=session.principal.user_id,
            target_user_id=user_id,
            scope=AssignmentScope.system(),
            resource_scope=AuthScope.system(),
        )
    except Exception as error:
        raise _map_error(error) from error
    return [
        EffectivePermissionResponse(
            permission=view.permission,
            sources=[PermissionSourceResponse(**source) for source in view.sources],
        )
        for view in views
    ]


# --- Workspace routes (trusted selected workspace only) ---


def _workspace_scope(caller) -> AssignmentScope:
    return AssignmentScope.workspace(caller.workspace_id)


@workspace_router.get(
    "/custom-roles",
    response_model=list[CustomRoleResponse],
    responses=problem_responses(401, 403, 500),
)
def list_workspace_custom_roles(
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
) -> list[CustomRoleResponse]:
    with_no_store(response)
    try:
        roles = _uc().list_custom_roles(
            actor_user_id=session.principal.user_id,
            scope=_workspace_scope(caller),
        )
    except Exception as error:
        raise _map_error(error) from error
    return [_role_response(role) for role in roles]


@workspace_router.post(
    "/custom-roles",
    response_model=CustomRoleResponse,
    status_code=201,
    responses=problem_responses(401, 403, 409, 422, 500),
)
def create_workspace_custom_role(
    body: CustomRoleBody,
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> CustomRoleResponse:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        role = _uc().create_custom_role(
            actor_user_id=session.principal.user_id,
            scope=_workspace_scope(caller),
            name=body.name,
            permissions=tuple(body.permissions),
        )
    except Exception as error:
        raise _map_error(error) from error
    return _role_response(role)


@workspace_router.patch(
    "/custom-roles/{role_id}",
    response_model=CustomRoleResponse,
    responses=problem_responses(401, 403, 404, 409, 422, 500),
)
def update_workspace_custom_role(
    role_id: str,
    body: UpdateCustomRoleBody,
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> CustomRoleResponse:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        role = _uc().update_custom_role(
            actor_user_id=session.principal.user_id,
            role_id=role_id,
            name=body.name,
            permissions=tuple(body.permissions) if body.permissions is not None else None,
            expected_scope=_workspace_scope(caller),
        )
    except Exception as error:
        raise _map_error(error) from error
    return _role_response(role)


@workspace_router.delete(
    "/custom-roles/{role_id}",
    status_code=204,
    responses=problem_responses(401, 403, 404, 409, 500),
)
def delete_workspace_custom_role(
    role_id: str,
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> Response:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        _uc().delete_custom_role(
            actor_user_id=session.principal.user_id,
            role_id=role_id,
            expected_scope=_workspace_scope(caller),
        )
    except Exception as error:
        raise _map_error(error) from error
    return Response(status_code=204)


@workspace_router.get(
    "/custom-roles/{role_id}/assignments",
    response_model=list[RoleAssignmentResponse],
    responses=problem_responses(401, 403, 404, 500),
)
def list_workspace_custom_role_assignments(
    role_id: str,
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
) -> list[RoleAssignmentResponse]:
    with_no_store(response)
    try:
        rows = _uc().list_role_assignment_principals(
            actor_user_id=session.principal.user_id,
            role_id=role_id,
            expected_scope=_workspace_scope(caller),
        )
    except Exception as error:
        raise _map_error(error) from error
    return [
        RoleAssignmentResponse(
            user_id=user_id, username=username, assigned_at=assigned_at
        )
        for user_id, username, assigned_at in rows
    ]


@workspace_router.post(
    "/custom-roles/{role_id}/assignments",
    status_code=204,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def assign_workspace_custom_role(
    role_id: str,
    body: AssignCustomRoleBody,
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> Response:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        _uc().assign_custom_role(
            actor_user_id=session.principal.user_id,
            role_id=role_id,
            target_user_id=body.user_id,
            expected_scope=_workspace_scope(caller),
        )
    except Exception as error:
        raise _map_error(error) from error
    return Response(status_code=204)


@workspace_router.delete(
    "/custom-roles/{role_id}/assignments/{user_id}",
    status_code=204,
    responses=problem_responses(401, 403, 404, 500),
)
def unassign_workspace_custom_role(
    role_id: str,
    user_id: str,
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> Response:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        _uc().unassign_custom_role(
            actor_user_id=session.principal.user_id,
            role_id=role_id,
            target_user_id=user_id,
            expected_scope=_workspace_scope(caller),
        )
    except Exception as error:
        raise _map_error(error) from error
    return Response(status_code=204)


@workspace_router.post(
    "/permission-grants",
    response_model=PermissionGrantResponse,
    status_code=201,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def grant_workspace_permission(
    body: PermissionGrantBody,
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> PermissionGrantResponse:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        grant = _uc().grant_permission(
            actor_user_id=session.principal.user_id,
            target_user_id=body.user_id,
            permission=body.permission,
            scope=_workspace_scope(caller),
        )
    except Exception as error:
        raise _map_error(error) from error
    return _grant_response(grant)


@workspace_router.delete(
    "/permission-grants",
    status_code=204,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def revoke_workspace_permission(
    body: PermissionGrantDeleteBody,
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> Response:
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        _uc().revoke_permission(
            actor_user_id=session.principal.user_id,
            target_user_id=body.user_id,
            permission=body.permission,
            scope=_workspace_scope(caller),
        )
    except Exception as error:
        raise _map_error(error) from error
    return Response(status_code=204)


@workspace_router.get(
    "/principals/{user_id}/effective-permissions",
    response_model=list[EffectivePermissionResponse],
    responses=problem_responses(401, 403, 404, 500),
)
def workspace_effective_permissions(
    user_id: str,
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
) -> list[EffectivePermissionResponse]:
    """Effective permissions for the trusted workspace including project.* holdings."""
    with_no_store(response)
    scope = _workspace_scope(caller)
    uc = _uc()
    try:
        workspace_views = uc.effective_permissions(
            actor_user_id=session.principal.user_id,
            target_user_id=user_id,
            scope=scope,
            resource_scope=AuthScope.workspace(caller.workspace_id),
        )
        # project.* holdings only contribute under AuthScope.project (#456/#538)
        project_views = uc.effective_permissions(
            actor_user_id=session.principal.user_id,
            target_user_id=user_id,
            scope=scope,
            resource_scope=AuthScope.project(caller.workspace_id, "*"),
        )
    except Exception as error:
        raise _map_error(error) from error
    merged: dict[str, list[dict[str, object]]] = {}
    for view in (*workspace_views, *project_views):
        bucket = merged.setdefault(view.permission, [])
        for source in view.sources:
            if source not in bucket:
                bucket.append(source)
    return [
        EffectivePermissionResponse(
            permission=permission,
            sources=[PermissionSourceResponse(**source) for source in sources],
        )
        for permission, sources in sorted(merged.items())
    ]
