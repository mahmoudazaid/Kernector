"""Provider-first System AI Settings HTTP routes (#465 UX)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr

from application.errors import ConfigurationError
from application.providers.refresh_provider_model_catalog import (
    UnknownCatalogAdapterError,
)
from application.providers.system_ai_providers import (
    AddProviderModelRequest,
    SaveSystemAiDefaultsRequest,
    UpsertOllamaProviderRequest,
    UpsertOpenRouterProviderRequest,
)
from composition.auth import (
    build_authorization_policy,
    build_auth_store,
    load_role_assignments,
    may_manage_system_settings,
    require_csrf,
)
from domain.providers.errors import (
    ProfileConflictError,
    ProfileCredentialError,
    ProfileValidationError,
)
from infrastructure.providers._vault import CredentialVaultStoreError
from infrastructure.providers.sql_system_ai_providers import SystemAiProviderStoreError
from domain.providers.system_ai_providers import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_PROBE_TIMEOUT,
    DEFAULT_OPENROUTER_BASE_URL,
    DEFAULT_PROVIDER_TIMEOUT,
    ProviderCardView,
    ProviderModelView,
    SystemAiDefaults,
)
from presentation.http.auth_session import CSRF_HEADER, with_no_store
from presentation.http.deps import AuthenticatedSessionDep, get_settings
from presentation.http.errors import problem_responses

router = APIRouter(prefix="/api/v1/system/ai", tags=["system-ai"])

# Connection-creation routes remain openrouter/ollama; catalog/defaults use str ids.
ProviderIdLiteral = Literal["openrouter", "ollama"]
CardStatusLiteral = Literal[
    "active", "disabled", "revoked", "connection_test_unavailable"
]
CredentialStatusLiteral = Literal["missing", "active", "disabled", "revoked"]
CatalogRefreshHealthLiteral = Literal["ok", "stale", "unavailable"]


class ProviderCardResponse(BaseModel):
    provider: str
    display_name: str
    status: CardStatusLiteral
    base_url: str | None = None
    request_timeout: float
    probe_timeout: float | None = None
    credential_key_hint: str | None = None
    credential_status: CredentialStatusLiteral | None = None
    available_model_count: int
    allowed_model_count: int
    supports_embeddings: bool
    models_discovery_status: Literal["ok", "unavailable"] | None = None
    catalog_refresh_health: CatalogRefreshHealthLiteral | None = None
    catalog_refresh_attempted_at: str | None = None
    catalog_refresh_succeeded_at: str | None = None


class ConnectAiConnectionBody(BaseModel):
    model_config = {"extra": "forbid"}

    base_url: str = Field(min_length=1)
    api_key: SecretStr | None = Field(
        default=None,
        json_schema_extra={"writeOnly": True, "format": "password"},
    )


class ProviderModelResponse(BaseModel):
    provider: str
    model_id: str
    display_name: str
    via_label: str
    supports_chat: bool
    supports_embedding: bool
    capability_status: Literal["verified", "unverified"]
    enabled: bool
    updated_at: str
    availability: Literal["available", "unavailable"] = "available"
    capability_source: str | None = None
    verified_at: str | None = None


class SystemAiDefaultsResponse(BaseModel):
    chat_provider: str | None = None
    chat_model: str | None = None
    embedding_provider: str | None = None
    embedding_model: str | None = None
    rewrite_note: str
    judge_note: str
    embedding_reindex_note: str
    configuration_requires_attention: bool = False


class OpenRouterProviderBody(BaseModel):
    display_name: str | None = None
    base_url: str | None = DEFAULT_OPENROUTER_BASE_URL
    request_timeout: float = Field(default=DEFAULT_PROVIDER_TIMEOUT, gt=0)
    api_key: SecretStr | None = Field(
        default=None,
        json_schema_extra={"writeOnly": True, "format": "password"},
    )


class OllamaProviderBody(BaseModel):
    display_name: str | None = None
    base_url: str | None = DEFAULT_OLLAMA_BASE_URL
    request_timeout: float = Field(default=DEFAULT_PROVIDER_TIMEOUT, gt=0)
    probe_timeout: float | None = Field(default=DEFAULT_OLLAMA_PROBE_TIMEOUT, gt=0)


class RotateKeyBody(BaseModel):
    api_key: SecretStr = Field(
        json_schema_extra={"writeOnly": True, "format": "password"}
    )


class AddModelBody(BaseModel):
    model_config = {"extra": "forbid"}

    model_id: str = Field(min_length=1)
    display_name: str | None = None


class RemoveModelBody(BaseModel):
    model_id: str = Field(min_length=1)


class SetModelEnabledBody(BaseModel):
    model_config = {"extra": "forbid"}

    model_id: str = Field(min_length=1)
    enabled: bool


class DefaultsBody(BaseModel):
    chat_provider: str | None = None
    chat_model: str | None = None
    embedding_provider: str | None = None
    embedding_model: str | None = None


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


def _repo():
    from composition.providers.system_ai_providers_wiring import (
        build_system_ai_providers_repository,
    )

    return build_system_ai_providers_repository(get_settings())


def _map_error(error: Exception, *, secret: str | None = None) -> HTTPException:
    from application.providers.detect_ai_connection import UnsupportedAiServiceError

    if isinstance(error, UnsupportedAiServiceError):
        detail = "Unsupported AI service"
        status = 422
    elif isinstance(error, ProfileValidationError):
        detail = str(error)
        status = 422
    elif isinstance(error, UnknownCatalogAdapterError):
        detail = "catalog refresh is not supported for this provider"
        status = 422
    elif isinstance(error, (ProfileCredentialError, ProfileConflictError)):
        detail = str(error)
        status = 409
    elif isinstance(
        error,
        (ConfigurationError, CredentialVaultStoreError, SystemAiProviderStoreError),
    ):
        detail = "System AI settings are temporarily unavailable."
        status = 503
    else:
        detail = "System AI settings are temporarily unavailable."
        status = 503
    if secret and secret in detail:
        detail = "System AI settings request failed."
    return HTTPException(status_code=status, detail=detail)


def _card(view: ProviderCardView) -> ProviderCardResponse:
    return ProviderCardResponse(
        provider=view.provider,
        display_name=view.display_name,
        status=view.status,
        base_url=view.base_url,
        request_timeout=view.request_timeout,
        probe_timeout=view.probe_timeout,
        credential_key_hint=view.credential_key_hint,
        credential_status=view.credential_status,
        available_model_count=view.available_model_count,
        allowed_model_count=view.allowed_model_count,
        supports_embeddings=view.supports_embeddings,
        models_discovery_status=view.models_discovery_status,
        catalog_refresh_health=view.catalog_refresh_health,
        catalog_refresh_attempted_at=view.catalog_refresh_attempted_at,
        catalog_refresh_succeeded_at=view.catalog_refresh_succeeded_at,
    )


def _resolve_api_key(provider: str) -> str | None:
    try:
        return _repo().reveal_active_secret(provider)
    except Exception:
        return None


def _model(view: ProviderModelView) -> ProviderModelResponse:
    return ProviderModelResponse(
        provider=view.provider,
        model_id=view.model_id,
        display_name=view.display_name,
        via_label=view.via_label,
        supports_chat=view.supports_chat,
        supports_embedding=view.supports_embedding,
        capability_status=view.capability_status,
        enabled=view.enabled,
        updated_at=view.updated_at,
        availability=view.availability,
        capability_source=view.capability_source,
        verified_at=view.verified_at,
    )


def _defaults(view: SystemAiDefaults) -> SystemAiDefaultsResponse:
    return SystemAiDefaultsResponse(
        chat_provider=view.chat_provider,
        chat_model=view.chat_model,
        embedding_provider=view.embedding_provider,
        embedding_model=view.embedding_model,
        rewrite_note=view.rewrite_note,
        judge_note=view.judge_note,
        embedding_reindex_note=view.embedding_reindex_note,
        configuration_requires_attention=view.configuration_requires_attention,
    )


@router.get(
    "/providers",
    response_model=list[ProviderCardResponse],
    responses=problem_responses(401, 403, 503),
)
def list_providers(
    session: AuthenticatedSessionDep, response: Response
) -> list[ProviderCardResponse]:
    _require_manage(session)
    with_no_store(response)
    try:
        return [_card(item) for item in _repo().list_provider_cards()]
    except Exception as error:
        raise _map_error(error) from error


@router.post(
    "/providers/connections",
    response_model=ProviderCardResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def connect_ai_provider(
    body: ConnectAiConnectionBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderCardResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    secret = body.api_key.get_secret_value() if body.api_key is not None else None
    try:
        from application.providers.detect_ai_connection import (
            DetectAndCreateAiConnection,
            DetectAndCreateAiConnectionRequest,
        )
        from composition.providers.catalog_wiring import (
            build_refresh_provider_model_catalog,
        )
        from infrastructure.llm.ai_connection_probes import (
            AiConnectionDetector,
            AiConnectionDiscoverer,
        )

        result = DetectAndCreateAiConnection(
            repository=_repo(),
            detector=AiConnectionDetector(),
            discoverer=AiConnectionDiscoverer(),
            catalog_refresh=build_refresh_provider_model_catalog(get_settings()),
        ).execute(
            DetectAndCreateAiConnectionRequest(
                base_url=body.base_url,
                api_key=secret,
                actor_user_id=session.principal.user_id,
            )
        )
        return _card(result.card)
    except Exception as error:
        raise _map_error(error, secret=secret) from error


@router.put(
    "/providers/{provider}/connection",
    response_model=ProviderCardResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def update_ai_connection(
    provider: ProviderIdLiteral,
    body: ConnectAiConnectionBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderCardResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    secret = body.api_key.get_secret_value() if body.api_key is not None else None
    try:
        from application.providers.detect_ai_connection import (
            DetectAndUpdateAiConnection,
            DetectAndUpdateAiConnectionRequest,
        )
        from composition.providers.catalog_wiring import (
            build_refresh_provider_model_catalog,
        )
        from infrastructure.llm.ai_connection_probes import (
            AiConnectionDetector,
            AiConnectionDiscoverer,
        )

        result = DetectAndUpdateAiConnection(
            repository=_repo(),
            detector=AiConnectionDetector(),
            discoverer=AiConnectionDiscoverer(),
            resolve_api_key=_resolve_api_key,
            catalog_refresh=build_refresh_provider_model_catalog(get_settings()),
        ).execute(
            DetectAndUpdateAiConnectionRequest(
                provider=provider,
                base_url=body.base_url,
                api_key=secret,
                actor_user_id=session.principal.user_id,
            )
        )
        return _card(result.card)
    except Exception as error:
        raise _map_error(error, secret=secret) from error


@router.post(
    "/providers/{provider}/models/rediscover",
    response_model=ProviderCardResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def rediscover_provider_models(
    provider: ProviderIdLiteral,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderCardResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        from application.providers.detect_ai_connection import RediscoverProviderModels
        from composition.providers.catalog_wiring import (
            build_refresh_provider_model_catalog,
        )
        from infrastructure.llm.ai_connection_probes import AiConnectionDiscoverer

        result = RediscoverProviderModels(
            repository=_repo(),
            discoverer=AiConnectionDiscoverer(),
            resolve_api_key=_resolve_api_key,
            catalog_refresh=build_refresh_provider_model_catalog(get_settings()),
        ).execute(provider)
        return _card(result.card)
    except Exception as error:
        raise _map_error(error) from error


@router.put(
    "/providers/openrouter",
    response_model=ProviderCardResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def put_openrouter(
    body: OpenRouterProviderBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderCardResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    secret = body.api_key.get_secret_value() if body.api_key is not None else None
    try:
        from application.providers.system_ai_providers import UpsertOpenRouterProvider

        view = UpsertOpenRouterProvider(repository=_repo()).execute(
            UpsertOpenRouterProviderRequest(
                display_name=body.display_name,
                base_url=body.base_url,
                request_timeout=body.request_timeout,
                api_key=secret,
                actor_user_id=session.principal.user_id,
            )
        )
        return _card(view)
    except Exception as error:
        raise _map_error(error, secret=secret) from error


@router.put(
    "/providers/ollama",
    response_model=ProviderCardResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def put_ollama(
    body: OllamaProviderBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderCardResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        from application.providers.system_ai_providers import UpsertOllamaProvider

        view = UpsertOllamaProvider(repository=_repo()).execute(
            UpsertOllamaProviderRequest(
                display_name=body.display_name,
                base_url=body.base_url,
                request_timeout=body.request_timeout,
                probe_timeout=body.probe_timeout,
            )
        )
        return _card(view)
    except Exception as error:
        raise _map_error(error) from error


@router.post(
    "/providers/{provider}/rotate",
    response_model=ProviderCardResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def rotate_provider_key(
    provider: ProviderIdLiteral,
    body: RotateKeyBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderCardResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    secret = body.api_key.get_secret_value()
    try:
        from application.providers.system_ai_providers import RotateSystemAiProviderKey

        view = RotateSystemAiProviderKey(repository=_repo()).execute(
            provider, api_key=secret, actor_user_id=session.principal.user_id
        )
        return _card(view)
    except Exception as error:
        raise _map_error(error, secret=secret) from error


@router.post(
    "/providers/{provider}/disable",
    response_model=ProviderCardResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def disable_provider(
    provider: ProviderIdLiteral,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderCardResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        from application.providers.system_ai_providers import DisableSystemAiProvider

        return _card(DisableSystemAiProvider(repository=_repo()).execute(provider))
    except Exception as error:
        raise _map_error(error) from error


@router.post(
    "/providers/{provider}/enable",
    response_model=ProviderCardResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def enable_provider(
    provider: ProviderIdLiteral,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderCardResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        from application.providers.system_ai_providers import EnableSystemAiProvider

        return _card(EnableSystemAiProvider(repository=_repo()).execute(provider))
    except Exception as error:
        raise _map_error(error) from error


@router.get(
    "/providers/{provider}/models",
    response_model=list[ProviderModelResponse],
    responses=problem_responses(401, 403, 422, 503),
)
def list_models(
    provider: str,
    session: AuthenticatedSessionDep,
    response: Response,
) -> list[ProviderModelResponse]:
    """Diagnostic listing — includes unavailable and unverified models."""
    _require_manage(session)
    with_no_store(response)
    try:
        return [_model(item) for item in _repo().list_models(provider)]
    except Exception as error:
        raise _map_error(error) from error


@router.get(
    "/providers/{provider}/models/eligible",
    response_model=list[ProviderModelResponse],
    responses=problem_responses(401, 403, 422, 503),
)
def list_eligible_models(
    provider: str,
    session: AuthenticatedSessionDep,
    response: Response,
    purpose: Literal["chat", "embedding"] = "chat",
) -> list[ProviderModelResponse]:
    """AI Defaults selector projection using the shared eligibility predicate."""
    _require_manage(session)
    with_no_store(response)
    try:
        return [
            _model(item)
            for item in _repo().list_eligible_default_models(
                provider, purpose=purpose
            )
        ]
    except Exception as error:
        raise _map_error(error) from error


@router.post(
    "/providers/{provider}/models/refresh",
    response_model=ProviderCardResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def refresh_provider_models(
    provider: str,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderCardResponse:
    """Refresh catalog evidence via registry-selected adapter (no provider branching)."""
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        from composition.providers.catalog_wiring import (
            build_refresh_provider_model_catalog,
        )

        result = build_refresh_provider_model_catalog(get_settings()).execute(
            provider
        )
        return _card(result.card)
    except Exception as error:
        raise _map_error(error) from error


@router.post(
    "/providers/{provider}/models",
    response_model=ProviderModelResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def add_model(
    provider: ProviderIdLiteral,
    body: AddModelBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderModelResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        from application.providers.system_ai_providers import AddProviderModel

        view = AddProviderModel(repository=_repo()).execute(
            provider,
            AddProviderModelRequest(
                model_id=body.model_id,
                display_name=body.display_name,
            ),
        )
        return _model(view)
    except Exception as error:
        raise _map_error(error) from error


@router.patch(
    "/providers/{provider}/models/enabled",
    response_model=ProviderModelResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def set_model_enabled(
    provider: ProviderIdLiteral,
    body: SetModelEnabledBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> ProviderModelResponse:
    """Toggle admin allowlist state without altering catalog evidence."""
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        from application.providers.system_ai_providers import SetProviderModelEnabled

        view = SetProviderModelEnabled(repository=_repo()).execute(
            provider, body.model_id, enabled=body.enabled
        )
        return _model(view)
    except Exception as error:
        raise _map_error(error) from error


@router.post(
    "/providers/{provider}/models/remove",
    status_code=204,
    response_class=Response,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def remove_model(
    provider: ProviderIdLiteral,
    body: RemoveModelBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> Response:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        from application.providers.system_ai_providers import RemoveProviderModel

        RemoveProviderModel(repository=_repo()).execute(provider, body.model_id)
        return Response(status_code=204)
    except Exception as error:
        raise _map_error(error) from error


@router.get(
    "/defaults",
    response_model=SystemAiDefaultsResponse,
    responses=problem_responses(401, 403, 503),
)
def get_defaults(
    session: AuthenticatedSessionDep, response: Response
) -> SystemAiDefaultsResponse:
    _require_manage(session)
    with_no_store(response)
    try:
        return _defaults(_repo().get_defaults())
    except Exception as error:
        raise _map_error(error) from error


@router.put(
    "/defaults",
    response_model=SystemAiDefaultsResponse,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def put_defaults(
    body: DefaultsBody,
    session: AuthenticatedSessionDep,
    response: Response,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> SystemAiDefaultsResponse:
    _require_manage(session)
    _require_csrf(session, x_csrf_token)
    with_no_store(response)
    try:
        from application.providers.system_ai_providers import SaveSystemAiDefaults

        view = SaveSystemAiDefaults(repository=_repo()).execute(
            SaveSystemAiDefaultsRequest(
                chat_provider=body.chat_provider,
                chat_model=body.chat_model,
                embedding_provider=body.embedding_provider,
                embedding_model=body.embedding_model,
            )
        )
        return _defaults(view)
    except Exception as error:
        raise _map_error(error) from error
