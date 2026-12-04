"""Permission schemes and scoped permission grant HTTP (#563)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field

from composition.auth import build_auth_store, require_csrf
from composition.auth.rbac_mutations import build_rbac_mutations
from domain.auth.authorization import AssignmentScope, AuthScope, PermissionScheme
from domain.auth.grant_mutations import GrantMutationDenied
from domain.auth.models import PermissionGrant
from presentation.http.auth_session import CSRF_HEADER, with_no_store
from presentation.http.deps import (
    AuthenticatedSessionDep,
    TrustedCallerDep,
    get_settings,
)
from presentation.http.errors import problem_responses

system_router = APIRouter(prefix="/api/v1/system/rbac", tags=["system-rbac"])
workspace_router = APIRouter(prefix="/api/v1/workspace/rbac", tags=["workspace-rbac"])


class PermissionGrantBody(BaseModel):
    model_config = {"extra": "forbid"}

    user_id: str = Field(min_length=1)
    permission: str = Field(min_length=1)


class PermissionGrantDeleteBody(BaseModel):
    model_config = {"extra": "forbid"}

    user_id: str = Field(min_length=1)
    permission: str = Field(min_length=1)


class SchemeBindingResponse(BaseModel):
    role_key: str
    permissions: list[str]


class PermissionSchemeResponse(BaseModel):
    scheme_id: str
    name: str
    bindings: list[SchemeBindingResponse]


class PermissionGrantResponse(BaseModel):
    principal_id: str
    permission: str
    scope_kind: Literal["system", "workspace"]
    workspace_id: str | None = None
    granted_at: str


class PermissionSourceResponse(BaseModel):
    type: Literal["fixed_role", "permission_scheme", "direct_grant"]
    id: str
    name: str | None = None
    scope: dict[str, object]


class EffectivePermissionResponse(BaseModel):
    permission: str
    sources: list[PermissionSourceResponse]


def _scheme_response(scheme: PermissionScheme) -> PermissionSchemeResponse:
    return PermissionSchemeResponse(
        scheme_id=scheme.scheme_id,
        name=scheme.name,
        bindings=[
            SchemeBindingResponse(
                role_key=binding.role_key,
                permissions=list(binding.permissions),
            )
            for binding in scheme.bindings
        ],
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
    if isinstance(error, LookupError):
        return HTTPException(status_code=404, detail="Not found.")
    return HTTPException(status_code=500, detail="Operational error.")


def _uc():
    settings = get_settings()
    return build_rbac_mutations(build_auth_store(settings))


# --- System routes ---


@system_router.get(
    "/permission-schemes",
    response_model=list[PermissionSchemeResponse],
    responses=problem_responses(401, 403, 500),
)
def list_permission_schemes(
    session: AuthenticatedSessionDep,
    response: Response,
) -> list[PermissionSchemeResponse]:
    with_no_store(response)
    try:
        schemes = _uc().list_permission_schemes(
            actor_user_id=session.principal.user_id,
        )
    except Exception as error:
        raise _map_error(error) from error
    return [_scheme_response(scheme) for scheme in schemes]


@system_router.get(
    "/permission-schemes/{scheme_id}",
    response_model=PermissionSchemeResponse,
    responses=problem_responses(401, 403, 404, 500),
)
def get_permission_scheme(
    scheme_id: str,
    session: AuthenticatedSessionDep,
    response: Response,
) -> PermissionSchemeResponse:
    with_no_store(response)
    try:
        scheme = _uc().get_permission_scheme(
            actor_user_id=session.principal.user_id,
            scheme_id=scheme_id,
        )
    except Exception as error:
        raise _map_error(error) from error
    return _scheme_response(scheme)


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
    "/permission-scheme",
    response_model=PermissionSchemeResponse,
    responses=problem_responses(401, 403, 404, 500),
)
def get_workspace_active_permission_scheme(
    session: AuthenticatedSessionDep,
    caller: TrustedCallerDep,
    response: Response,
) -> PermissionSchemeResponse:
    with_no_store(response)
    try:
        scheme = _uc().get_workspace_active_scheme(
            actor_user_id=session.principal.user_id,
            workspace_id=caller.workspace_id,
        )
    except Exception as error:
        raise _map_error(error) from error
    return _scheme_response(scheme)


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
