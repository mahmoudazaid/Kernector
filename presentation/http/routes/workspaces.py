"""Workspace list and create HTTP routes (#457, #583)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field

from application.auth.create_workspace import (
    CreateWorkspace,
    WorkspaceCreateDeniedError,
)
from application.auth.list_workspaces import list_workspaces_for_caller
from composition.auth import (
    build_authorization_policy,
    build_auth_store,
    load_role_assignments,
    require_csrf,
)
from composition.auth.system_settings_permission import (
    may_create_system_workspaces,
    may_manage_system_workspaces,
)
from domain.auth.workspace_validation import WorkspaceValidationError
from infrastructure.auth.errors import DuplicateWorkspaceError
from presentation.http.auth_session import CSRF_HEADER, with_no_store
from presentation.http.deps import AuthenticatedSessionDep, get_settings
from presentation.http.errors import problem_responses

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])


class WorkspaceListItemResponse(BaseModel):
    id: str
    name: str
    lifecycle: Literal["active", "archived"]
    role: str | None = Field(
        description="Active membership role, or null when the caller has none."
    )
    available_actions: list[str]


class WorkspaceListResponse(BaseModel):
    available_actions: list[str]
    workspaces: list[WorkspaceListItemResponse]


class CreateWorkspaceBody(BaseModel):
    """Loose body so authz and domain validation own rejection (#583)."""

    model_config = {"extra": "forbid"}

    workspace_id: str
    name: str


class WorkspaceCreateResponse(BaseModel):
    id: str
    name: str
    lifecycle: Literal["active", "archived"]
    created_by_user_id: str


def _require_csrf(session, token: str | None) -> None:
    if not require_csrf(token, session.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF validation failed")


@router.get(
    "",
    response_model=WorkspaceListResponse,
    responses=problem_responses(401, 500),
)
def list_workspaces(
    session: AuthenticatedSessionDep,
    response: Response,
) -> WorkspaceListResponse:
    """List workspaces visible to the signed-in caller with available actions."""
    settings = get_settings()
    store = build_auth_store(settings)
    assignments = load_role_assignments(store, session.principal.user_id)
    authz_policy = build_authorization_policy()
    system_wide = may_manage_system_workspaces(
        authz_policy=authz_policy,
        assignments=assignments,
    )
    can_create = may_create_system_workspaces(
        authz_policy=authz_policy,
        assignments=assignments,
    )
    result = list_workspaces_for_caller(
        registry=store,
        memberships=store,
        principal_id=session.principal.user_id,
        system_wide=system_wide,
        can_create=can_create,
    )
    with_no_store(response)
    return WorkspaceListResponse(
        available_actions=list(result.available_actions),
        workspaces=[
            WorkspaceListItemResponse(
                id=row.workspace_id,
                name=row.name,
                lifecycle=row.lifecycle,  # type: ignore[arg-type]
                role=row.role,
                available_actions=list(row.available_actions),
            )
            for row in result.workspaces
        ],
    )


@router.post(
    "",
    response_model=WorkspaceCreateResponse,
    status_code=201,
    responses=problem_responses(401, 403, 409, 422, 500),
)
def create_workspace(
    body: CreateWorkspaceBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> WorkspaceCreateResponse:
    """Create a workspace when the caller has ``system.workspaces.create``."""
    _require_csrf(session, x_csrf_token)
    settings = get_settings()
    store = build_auth_store(settings)
    authz_policy = build_authorization_policy()

    def may_create(actor_user_id: str) -> bool:
        assignments = load_role_assignments(store, actor_user_id)
        return may_create_system_workspaces(
            authz_policy=authz_policy,
            assignments=assignments,
        )

    use_case = CreateWorkspace(store=store, may_create=may_create)
    try:
        record = use_case.execute(
            actor_user_id=session.principal.user_id,
            workspace_id=body.workspace_id,
            name=body.name,
        )
    except WorkspaceCreateDeniedError as error:
        raise HTTPException(status_code=403, detail="Forbidden.") from error
    except WorkspaceValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except DuplicateWorkspaceError as error:
        raise HTTPException(
            status_code=409, detail="workspace_id_taken"
        ) from error
    with_no_store(response)
    assert record.created_by_user_id is not None
    return WorkspaceCreateResponse(
        id=record.workspace_id,
        name=record.name,
        lifecycle=record.lifecycle,  # type: ignore[arg-type]
        created_by_user_id=record.created_by_user_id,
    )
