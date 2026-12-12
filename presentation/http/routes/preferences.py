"""Per-user preferences and workspace selection routes (#182, #447, #36)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from application.auth.preference_eligibility import (
    PreferenceEligibilityUnavailableError,
    project_preference_pair,
    require_preference_pair,
)
from application.errors import ApplicationValidationError
from composition.auth import (
    NoActiveMembershipError,
    build_auth_store,
    is_active_system_admin,
    require_csrf,
    resolve_session,
    resolve_trusted_project_access_caller,
)
from composition.auth.preference_eligibility_wiring import (
    build_preference_providers_repository,
)
from presentation.http.auth_session import (
    CSRF_HEADER,
    with_no_store,
)
from presentation.http.deps import RuntimeSettingsDep, get_settings
from presentation.http.errors import Problem, problem_responses

router = APIRouter(prefix="/api/v1/me", tags=["preferences"])


class PreferencesResponse(BaseModel):
    provider: str | None = None
    model: str | None = None
    usable: bool = False


class PreferencesUpdate(BaseModel):
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)


class WorkspaceSelectionUpdate(BaseModel):
    workspace_id: str = Field(min_length=1, max_length=64)


class WorkspaceSelectionResponse(BaseModel):
    workspace_id: str


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="Authentication is required.")


def _invalid_preferences(request: Request) -> JSONResponse:
    problem = Problem(
        type="https://kernector.dev/problems/invalid_preferences",
        title="Invalid preferences",
        status=422,
        detail="provider/model pair is not available in the runtime catalog",
        code="invalid_preferences",
        instance=str(request.url.path),
    )
    return JSONResponse(
        status_code=422,
        content=problem.model_dump(exclude_none=True),
        media_type="application/problem+json",
        headers={"Cache-Control": "no-store"},
    )


def _eligibility_unavailable(request: Request) -> JSONResponse:
    problem = Problem(
        type="https://kernector.dev/problems/preference_eligibility_unavailable",
        title="Preference eligibility unavailable",
        status=503,
        detail="preference eligibility data is temporarily unavailable",
        code="preference_eligibility_unavailable",
        instance=str(request.url.path),
    )
    return JSONResponse(
        status_code=503,
        content=problem.model_dump(exclude_none=True),
        media_type="application/problem+json",
        headers={"Cache-Control": "no-store"},
    )


@router.get(
    "/preferences",
    responses=problem_responses(401, 500, 503),
)
def get_preferences(
    request: Request,
    response: Response,
    runtime: RuntimeSettingsDep,
) -> PreferencesResponse:
    settings = get_settings()
    auth = settings.auth
    store = build_auth_store(settings)
    resolved = resolve_session(
        store, auth, request.cookies.get(auth.cookie_name)
    )
    if resolved is None:
        raise _unauthorized()
    catalog = runtime.execute()
    stored = store.get_preferences(resolved.principal.user_id)
    try:
        repo = build_preference_providers_repository(settings)
        view = project_preference_pair(
            repo,
            catalog,
            provider=None if stored is None else stored.provider,
            model=None if stored is None else stored.model,
        )
    except PreferenceEligibilityUnavailableError:
        return _eligibility_unavailable(request)  # type: ignore[return-value]
    with_no_store(response)
    return PreferencesResponse(
        provider=view.provider,
        model=view.model,
        usable=view.usable,
    )


@router.put(
    "/preferences",
    responses=problem_responses(401, 403, 422, 500, 503),
)
def put_preferences(
    body: PreferencesUpdate,
    request: Request,
    response: Response,
    runtime: RuntimeSettingsDep,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> PreferencesResponse:
    settings = get_settings()
    auth = settings.auth
    store = build_auth_store(settings)
    resolved = resolve_session(
        store, auth, request.cookies.get(auth.cookie_name)
    )
    if resolved is None:
        raise _unauthorized()
    if not require_csrf(x_csrf_token, resolved.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF validation failed")
    catalog = runtime.execute()
    try:
        repo = build_preference_providers_repository(settings)
        require_preference_pair(repo, catalog, body.provider, body.model)
    except PreferenceEligibilityUnavailableError:
        return _eligibility_unavailable(request)  # type: ignore[return-value]
    except ApplicationValidationError:
        return _invalid_preferences(request)  # type: ignore[return-value]
    store.put_preferences(
        resolved.principal.user_id,
        provider=body.provider,
        model=body.model,
    )
    try:
        view = project_preference_pair(
            repo, catalog, provider=body.provider, model=body.model
        )
    except PreferenceEligibilityUnavailableError:
        return _eligibility_unavailable(request)  # type: ignore[return-value]
    with_no_store(response)
    return PreferencesResponse(
        provider=view.provider,
        model=view.model,
        usable=view.usable,
    )


@router.put(
    "/workspace",
    responses=problem_responses(401, 403, 500),
)
def put_workspace_selection(
    body: WorkspaceSelectionUpdate,
    request: Request,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> WorkspaceSelectionResponse:
    """Persist a membership-validated workspace selection on the session (#447)."""
    settings = get_settings()
    auth = settings.auth
    store = build_auth_store(settings)
    resolved = resolve_session(
        store, auth, request.cookies.get(auth.cookie_name)
    )
    if resolved is None:
        raise _unauthorized()
    if not require_csrf(x_csrf_token, resolved.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF validation failed")
    try:
        caller = resolve_trusted_project_access_caller(
            resolved.principal,
            body.workspace_id,
            store,
            membership_independent=is_active_system_admin(
                store, resolved.principal.user_id
            ),
        )
    except NoActiveMembershipError as error:
        raise HTTPException(
            status_code=403,
            detail="Workspace membership is required.",
        ) from error
    store.set_session_selected_workspace(
        resolved.session_id, caller.workspace_id
    )
    with_no_store(response)
    return WorkspaceSelectionResponse(workspace_id=caller.workspace_id)
