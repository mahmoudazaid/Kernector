"""Workspace list HTTP routes (#457)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from application.auth.list_workspaces import list_workspaces_for_caller
from composition.auth import (
    build_authorization_policy,
    build_auth_store,
    load_role_assignments,
)
from composition.auth.system_settings_permission import may_manage_system_workspaces
from presentation.http.auth_session import with_no_store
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
    system_wide = may_manage_system_workspaces(
        authz_policy=build_authorization_policy(),
        assignments=assignments,
    )
    result = list_workspaces_for_caller(
        registry=store,
        memberships=store,
        principal_id=session.principal.user_id,
        system_wide=system_wide,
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
