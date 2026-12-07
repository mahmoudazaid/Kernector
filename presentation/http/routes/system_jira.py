"""System Admin Jira OAuth application settings HTTP routes (#570)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr

from application.errors import ApplicationValidationError, ConfigurationError
from application.jira.oauth_app_settings import (
    UpsertJiraOAuthAppRequest,
    UpsertJiraOAuthAppSettings,
    get_safe_jira_oauth_app_view,
    list_safe_jira_oauth_app_views,
    oauth_credential_provider,
)
from composition.auth import (
    build_authorization_policy,
    build_auth_store,
    load_role_assignments,
    may_manage_system_settings,
    require_csrf,
)
from domain.jira.oauth_app import SafeJiraOAuthAppView
from domain.providers.credentials import key_hint_for_secret
from presentation.http.auth_session import CSRF_HEADER, with_no_store
from presentation.http.deps import AuthenticatedSessionDep, get_settings
from presentation.http.errors import problem_responses

router = APIRouter(prefix="/api/v1/system/jira", tags=["system-jira"])

EditionLiteral = Literal["cloud", "data_center"]
CredentialStatusLiteral = Literal["missing", "active", "disabled", "revoked"]


class JiraOAuthAppCardResponse(BaseModel):
    edition: EditionLiteral
    client_id: str | None = None
    redirect_uri: str | None = None
    frontend_redirect: str | None = None
    credential_status: CredentialStatusLiteral
    credential_key_hint: str | None = None
    complete: bool
    updated_at: str | None = None


class UpsertJiraOAuthAppBody(BaseModel):
    model_config = {"extra": "forbid"}

    client_id: str = Field(min_length=1)
    redirect_uri: str = Field(min_length=1)
    frontend_redirect: str = Field(min_length=1)
    client_secret: SecretStr | None = Field(
        default=None,
        json_schema_extra={"writeOnly": True, "format": "password"},
    )


class RotateJiraOAuthSecretBody(BaseModel):
    model_config = {"extra": "forbid"}

    client_secret: SecretStr = Field(
        json_schema_extra={"writeOnly": True, "format": "password"},
    )


def _forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="Forbidden.")


def _require_manage(session) -> None:
    settings = get_settings()
    assignments = load_role_assignments(
        build_auth_store(settings), session.principal.user_id
    )
    if not may_manage_system_settings(
        authz_policy=build_authorization_policy(),
        assignments=assignments,
    ):
        raise _forbidden()


def _require_csrf(session, token: str | None) -> None:
    if not require_csrf(token, session.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF validation failed")


def _stores():
    from composition.jira.oauth_app import (
        catalog_path_for_jira_oauth_apps,
        secret_crypto_for_jira_oauth_apps,
    )
    from composition.providers.stores import build_deployment_credential_store
    from infrastructure.connectors.jira.sql_oauth_apps import SqlJiraOAuthAppStore
    from infrastructure.providers.sql_deployment_reveal import (
        SqlDeploymentCredentialSecretReveal,
    )

    settings = get_settings()
    path = catalog_path_for_jira_oauth_apps(settings)
    apps = SqlJiraOAuthAppStore(path)
    credentials = build_deployment_credential_store(settings)
    reveal = SqlDeploymentCredentialSecretReveal(
        path, crypto=secret_crypto_for_jira_oauth_apps(settings)
    )
    return apps, credentials, reveal


def _card(view: SafeJiraOAuthAppView) -> JiraOAuthAppCardResponse:
    return JiraOAuthAppCardResponse(
        edition=view.edition,
        client_id=view.client_id,
        redirect_uri=view.redirect_uri,
        frontend_redirect=view.frontend_redirect,
        credential_status=view.credential_status,
        credential_key_hint=view.credential_key_hint,
        complete=view.complete,
        updated_at=view.updated_at,
    )


def _map_error(error: Exception, *, secret: str | None = None) -> HTTPException:
    detail = str(error)
    if secret and secret in detail:
        detail = "Invalid Jira OAuth application settings."
    if isinstance(error, ApplicationValidationError):
        return HTTPException(status_code=422, detail=detail)
    if isinstance(error, ConfigurationError):
        return HTTPException(
            status_code=503,
            detail="Jira OAuth application settings are temporarily unavailable.",
        )
    return HTTPException(
        status_code=503,
        detail="Jira OAuth application settings are temporarily unavailable.",
    )


@router.get(
    "/oauth-apps",
    response_model=list[JiraOAuthAppCardResponse],
    responses=problem_responses(401, 403, 503),
)
def list_jira_oauth_apps(
    session: AuthenticatedSessionDep,
    response: Response,
) -> list[JiraOAuthAppCardResponse]:
    _require_manage(session)
    with_no_store(response)
    try:
        apps, credentials, _reveal = _stores()
        return [_card(view) for view in list_safe_jira_oauth_app_views(apps, credentials)]
    except Exception as error:
        raise _map_error(error) from error


@router.get(
    "/oauth-apps/{edition}",
    response_model=JiraOAuthAppCardResponse,
    responses=problem_responses(401, 403, 422, 503),
)
def get_jira_oauth_app(
    edition: EditionLiteral,
    session: AuthenticatedSessionDep,
    response: Response,
) -> JiraOAuthAppCardResponse:
    _require_manage(session)
    with_no_store(response)
    try:
        apps, credentials, _reveal = _stores()
        return _card(
            get_safe_jira_oauth_app_view(apps, credentials, edition=edition)
        )
    except Exception as error:
        raise _map_error(error) from error


@router.put(
    "/oauth-apps/{edition}",
    response_model=JiraOAuthAppCardResponse,
    responses=problem_responses(401, 403, 422, 503),
)
def put_jira_oauth_app(
    edition: EditionLiteral,
    body: UpsertJiraOAuthAppBody,
    session: AuthenticatedSessionDep,
    response: Response,
    csrf: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> JiraOAuthAppCardResponse:
    _require_manage(session)
    _require_csrf(session, csrf)
    with_no_store(response)
    secret = None if body.client_secret is None else body.client_secret.get_secret_value()
    try:
        apps, credentials, reveal = _stores()
        view = UpsertJiraOAuthAppSettings(
            app_store=apps, credential_store=credentials, reveal=reveal
        )(
            UpsertJiraOAuthAppRequest(
                edition=edition,
                client_id=body.client_id,
                redirect_uri=body.redirect_uri,
                frontend_redirect=body.frontend_redirect,
                client_secret=secret,
                actor_user_id=session.principal.user_id,
            )
        )
        return _card(view)
    except Exception as error:
        raise _map_error(error, secret=secret) from error


@router.post(
    "/oauth-apps/{edition}/rotate-secret",
    response_model=JiraOAuthAppCardResponse,
    responses=problem_responses(401, 403, 422, 503),
)
def rotate_jira_oauth_secret(
    edition: EditionLiteral,
    body: RotateJiraOAuthSecretBody,
    session: AuthenticatedSessionDep,
    response: Response,
    csrf: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> JiraOAuthAppCardResponse:
    _require_manage(session)
    _require_csrf(session, csrf)
    with_no_store(response)
    secret = body.client_secret.get_secret_value()
    try:
        apps, credentials, reveal = _stores()
        current = get_safe_jira_oauth_app_view(apps, credentials, edition=edition)
        if (
            current.client_id is None
            or current.redirect_uri is None
            or current.frontend_redirect is None
        ):
            raise ApplicationValidationError(
                "Configure client_id, redirect_uri, and frontend_redirect before rotating"
            )
        view = UpsertJiraOAuthAppSettings(
            app_store=apps, credential_store=credentials, reveal=reveal
        )(
            UpsertJiraOAuthAppRequest(
                edition=edition,
                client_id=current.client_id,
                redirect_uri=current.redirect_uri,
                frontend_redirect=current.frontend_redirect,
                client_secret=secret,
                actor_user_id=session.principal.user_id,
            )
        )
        # Ensure hint updates even if upsert path short-circuits oddly.
        if view.credential_key_hint != key_hint_for_secret(secret) and view.complete:
            _ = oauth_credential_provider(edition)
        return _card(view)
    except Exception as error:
        raise _map_error(error, secret=secret) from error
