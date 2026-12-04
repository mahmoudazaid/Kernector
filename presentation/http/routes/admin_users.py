"""Admin local-user management HTTP routes (#454)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr, field_validator

from application.auth.user_admin import (
    CannotDisableSelfError,
    LastSystemAdminProtectedError,
    UserAdminNotFoundError,
    UsernameTakenError,
    UserSummary,
)
from application.errors import InputRejectedError
from composition.auth import (
    build_authorization_policy,
    build_auth_store,
    load_role_assignments,
    require_csrf,
)
from composition.auth.system_settings_permission import may_manage_system_users
from composition.auth.user_admin import build_user_admin_use_cases
from domain.auth.password_policy import PasswordPolicyError
from presentation.http.auth_session import CSRF_HEADER, with_no_store
from presentation.http.deps import AuthenticatedSessionDep, get_settings
from presentation.http.errors import problem_responses

router = APIRouter(prefix="/api/v1/admin/users", tags=["admin-users"])

_USERNAME_MAX_LEN = 64


class AdminUserResponse(BaseModel):
    user_id: str
    username: str
    status: Literal["active", "disabled"]
    created_at: str
    updated_at: str


class CreateAdminUserBody(BaseModel):
    model_config = {"extra": "forbid"}

    username: str = Field(min_length=1, max_length=_USERNAME_MAX_LEN)
    password: SecretStr = Field(
        json_schema_extra={"writeOnly": True, "format": "password"},
    )

    @field_validator("username")
    @classmethod
    def username_stripped_nonempty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("username is required")
        return cleaned


class ResetAdminUserPasswordBody(BaseModel):
    model_config = {"extra": "forbid"}

    password: SecretStr = Field(
        json_schema_extra={"writeOnly": True, "format": "password"},
    )


def _forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="Forbidden.")


def _require_manage(session) -> None:
    settings = get_settings()
    assignments = load_role_assignments(
        build_auth_store(settings), session.principal.user_id
    )
    if not may_manage_system_users(
        authz_policy=build_authorization_policy(),
        assignments=assignments,
    ):
        raise _forbidden()


def _require_csrf(session, token: str | None) -> None:
    if not require_csrf(token, session.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF validation failed")


def _uc():
    return build_user_admin_use_cases(get_settings())


def _response(summary: UserSummary) -> AdminUserResponse:
    return AdminUserResponse(
        user_id=summary.user_id,
        username=summary.username,
        status=summary.status,
        created_at=summary.created_at,
        updated_at=summary.updated_at,
    )


def _map_error(error: Exception) -> HTTPException:
    if isinstance(error, CannotDisableSelfError):
        return HTTPException(status_code=409, detail="cannot_disable_self")
    if isinstance(error, LastSystemAdminProtectedError):
        return HTTPException(status_code=409, detail="last_system_admin")
    if isinstance(error, UsernameTakenError):
        return HTTPException(status_code=409, detail="username_taken")
    if isinstance(error, UserAdminNotFoundError):
        return HTTPException(status_code=404, detail="Not found.")
    if isinstance(error, (PasswordPolicyError, InputRejectedError)):
        return HTTPException(status_code=422, detail=str(error))
    return HTTPException(status_code=500, detail="Operational error.")


@router.get(
    "",
    response_model=list[AdminUserResponse],
    responses=problem_responses(401, 403, 500),
)
def list_admin_users(
    session: AuthenticatedSessionDep,
    response: Response,
) -> list[AdminUserResponse]:
    _require_manage(session)
    with_no_store(response)
    return [_response(row) for row in _uc().list.execute()]


@router.post(
    "",
    response_model=AdminUserResponse,
    status_code=201,
    responses=problem_responses(401, 403, 409, 422, 500),
)
def create_admin_user(
    body: CreateAdminUserBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> AdminUserResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        summary = _uc().create.execute(
            body.username,
            body.password.get_secret_value(),
        )
    except Exception as error:
        raise _map_error(error) from error
    return _response(summary)


@router.post(
    "/{user_id}/disable",
    response_model=AdminUserResponse,
    responses=problem_responses(401, 403, 404, 409, 500),
)
def disable_admin_user(
    user_id: str,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> AdminUserResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        summary = _uc().disable.execute(
            user_id, actor_user_id=session.principal.user_id
        )
    except Exception as error:
        raise _map_error(error) from error
    return _response(summary)


@router.post(
    "/{user_id}/reactivate",
    response_model=AdminUserResponse,
    responses=problem_responses(401, 403, 404, 500),
)
def reactivate_admin_user(
    user_id: str,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> AdminUserResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        summary = _uc().reactivate.execute(user_id)
    except Exception as error:
        raise _map_error(error) from error
    return _response(summary)


@router.post(
    "/{user_id}/password",
    response_model=AdminUserResponse,
    responses=problem_responses(401, 403, 404, 422, 500),
)
def reset_admin_user_password(
    user_id: str,
    body: ResetAdminUserPasswordBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> AdminUserResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        summary = _uc().reset_password.execute(
            user_id, body.password.get_secret_value()
        )
    except Exception as error:
        raise _map_error(error) from error
    return _response(summary)
