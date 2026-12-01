"""Deployment System AI Settings HTTP routes (#465)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr

from application.errors import ConfigurationError
from composition.auth import (
    build_authorization_policy,
    build_auth_store,
    load_role_assignments,
    may_manage_system_settings,
    require_csrf,
)
from domain.providers.errors import ProfileCredentialError, ProfileValidationError
from domain.providers.system_ai import SYSTEM_AI_PURPOSE_NOTES, SystemAiSettingsView
from infrastructure.providers._vault import CredentialVaultStoreError
from infrastructure.providers.sql_system_ai import SystemAiConfigurationStoreError
from presentation.http.auth_session import CSRF_HEADER, with_no_store
from presentation.http.deps import AuthenticatedSessionDep, get_settings
from presentation.http.errors import problem_responses

router = APIRouter(prefix="/api/v1/system", tags=["system-ai"])

OpenRouterCredentialStatusLiteral = Literal[
    "missing", "active", "disabled", "revoked"
]


class SystemAiSettingsResponse(BaseModel):
    configured: bool
    primary_provider: str | None = None
    provider_base_url: str | None = None
    default_chat_model: str | None = None
    allowed_chat_models: list[str] = Field(default_factory=list)
    embedding_model: str | None = None
    provider_timeout: float | None = None
    ollama_base_url: str | None = None
    ollama_default_model: str | None = None
    ollama_timeout: float | None = None
    ollama_probe_timeout: float | None = None
    openrouter_credential_status: OpenRouterCredentialStatusLiteral
    openrouter_credential_key_hint: str | None = None
    purpose_notes: list[str] = Field(
        default_factory=lambda: list(SYSTEM_AI_PURPOSE_NOTES)
    )


class SystemAiSettingsUpdate(BaseModel):
    primary_provider: str = Field(min_length=1)
    provider_base_url: str | None = None
    default_chat_model: str = Field(min_length=1)
    allowed_chat_models: list[str] = Field(min_length=1)
    embedding_model: str = Field(min_length=1)
    provider_timeout: float = Field(gt=0)
    ollama_base_url: str | None = None
    ollama_default_model: str | None = None
    ollama_timeout: float | None = Field(default=None, gt=0)
    ollama_probe_timeout: float | None = Field(default=None, gt=0)
    openrouter_api_key: SecretStr | None = Field(
        default=None,
        json_schema_extra={"writeOnly": True, "format": "password"},
    )


def _forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="Forbidden.")


def _require_system_settings_manage(session) -> None:
    settings = get_settings()
    store = build_auth_store(settings)
    assignments = load_role_assignments(store, session.principal.user_id)
    if not may_manage_system_settings(
        authz_policy=build_authorization_policy(),
        assignments=assignments,
    ):
        raise _forbidden()


def _to_response(view: SystemAiSettingsView) -> SystemAiSettingsResponse:
    return SystemAiSettingsResponse(
        configured=view.configured,
        primary_provider=view.primary_provider,
        provider_base_url=view.provider_base_url,
        default_chat_model=view.default_chat_model,
        allowed_chat_models=list(view.allowed_chat_models),
        embedding_model=view.embedding_model,
        provider_timeout=view.provider_timeout,
        ollama_base_url=view.ollama_base_url,
        ollama_default_model=view.ollama_default_model,
        ollama_timeout=view.ollama_timeout,
        ollama_probe_timeout=view.ollama_probe_timeout,
        openrouter_credential_status=view.openrouter_credential_status,
        openrouter_credential_key_hint=view.openrouter_credential_key_hint,
        purpose_notes=list(view.purpose_notes),
    )


def _map_write_error(error: Exception) -> HTTPException:
    if isinstance(error, ProfileValidationError):
        return HTTPException(status_code=422, detail=str(error))
    if isinstance(error, ProfileCredentialError):
        return HTTPException(status_code=409, detail=str(error))
    if isinstance(
        error,
        (
            ConfigurationError,
            CredentialVaultStoreError,
            SystemAiConfigurationStoreError,
        ),
    ):
        return HTTPException(
            status_code=503, detail="System AI settings are temporarily unavailable."
        )
    return HTTPException(
        status_code=503, detail="System AI settings are temporarily unavailable."
    )


@router.get(
    "/ai",
    response_model=SystemAiSettingsResponse,
    responses=problem_responses(401, 403, 503),
)
def get_system_ai(
    session: AuthenticatedSessionDep,
    response: Response,
) -> SystemAiSettingsResponse:
    """Return the singleton System AI Settings view (metadata only)."""
    _require_system_settings_manage(session)
    with_no_store(response)
    try:
        from composition.providers.system_ai_settings import build_get_system_ai_settings

        view = build_get_system_ai_settings(get_settings()).execute()
    except Exception as error:
        raise _map_write_error(error) from error
    return _to_response(view)


@router.put(
    "/ai",
    response_model=SystemAiSettingsResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def put_system_ai(
    body: SystemAiSettingsUpdate,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> SystemAiSettingsResponse:
    """Create/update general System AI configuration (write-only OpenRouter key)."""
    _require_system_settings_manage(session)
    if not require_csrf(x_csrf_token, session.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF validation failed")
    with_no_store(response)
    secret = None
    if body.openrouter_api_key is not None:
        secret = body.openrouter_api_key.get_secret_value()
    try:
        from application.providers.save_system_ai_settings import (
            SaveSystemAiSettingsRequest,
        )
        from composition.providers.system_ai_settings import (
            build_save_system_ai_settings,
        )

        view = build_save_system_ai_settings(get_settings()).execute(
            SaveSystemAiSettingsRequest(
                primary_provider=body.primary_provider,
                provider_base_url=body.provider_base_url,
                default_chat_model=body.default_chat_model,
                allowed_chat_models=body.allowed_chat_models,
                embedding_model=body.embedding_model,
                provider_timeout=body.provider_timeout,
                ollama_base_url=body.ollama_base_url,
                ollama_default_model=body.ollama_default_model,
                ollama_timeout=body.ollama_timeout,
                ollama_probe_timeout=body.ollama_probe_timeout,
                openrouter_api_key=secret,
                actor_user_id=session.principal.user_id,
            )
        )
    except Exception as error:
        mapped = _map_write_error(error)
        # Never echo submitted secrets in Problem Details.
        if secret and secret in str(mapped.detail):
            mapped = HTTPException(
                status_code=mapped.status_code,
                detail="System AI settings request failed.",
            )
        raise mapped from error
    return _to_response(view)
