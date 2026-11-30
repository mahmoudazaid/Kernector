"""Workspace AI Settings HTTP contracts (#465)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from application.errors import ConfigurationError
from application.providers.profiles import ActivateWorkspaceAiProfileRequest
from composition.auth import (
    build_auth_store,
    require_csrf,
    resolve_session,
)
from composition.auth.project_permission import may_manage_ai_settings
from composition.providers.integration_registry import (
    build_provider_settings_integration_registry,
)
from composition.providers.stores import build_workspace_ai_settings
from domain.errors import UnknownProviderError
from domain.providers.capabilities import (
    capabilities_for,
    known_providers,
    supports,
)
from domain.providers.credentials import WorkspaceCredential
from domain.providers.errors import (
    CredentialConflictError,
    CredentialInactiveError,
    CredentialNotFoundError,
    ProfileActivationError,
    ProfileCredentialError,
    ProfileNotFoundError,
    ProfileValidationError,
)
from domain.providers.profiles import WorkspaceAiProfile
from presentation.http.auth_session import CSRF_HEADER, with_no_store
from presentation.http.deps import (
    AuthorizationPolicyDep,
    RoleAssignmentsDep,
    TrustedCallerDep,
    get_settings,
)
from presentation.http.errors import problem_responses

router = APIRouter(prefix="/api/v1/workspace/ai", tags=["workspace-ai-settings"])

_PURPOSES = ("chat", "rewrite", "embedding", "judge")


class CredentialSecretBody(BaseModel):
    """Write-only secret body — never used as a response schema."""

    model_config = ConfigDict(extra="forbid")

    secret: SecretStr = Field(min_length=1)


class CredentialMetadataResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    credential_id: str
    workspace_id: str
    provider: str
    key_hint: str
    status: str
    encryption_key_version: int
    created_by: str
    created_at: str
    updated_at: str
    rotated_at: str | None = None


class CredentialTestResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["configured", "invalid-key", "unavailable"]


class ProviderSettingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    supported_purposes: list[str]
    custom_base_url: bool
    model_discovery: bool
    parameters: list[str]
    integration_available: bool


class PurposeProfileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    base_url: str | None = None
    credential_id: str | None = None
    parameters: dict[str, Any] | None = None


class PurposeProfileResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str
    workspace_id: str
    purpose: str
    provider: str
    model_id: str
    base_url: str | None
    credential_id: str | None
    parameters: dict[str, Any]
    status: str
    created_at: str
    updated_at: str


def _credential_response(row: WorkspaceCredential) -> CredentialMetadataResponse:
    return CredentialMetadataResponse(
        credential_id=row.credential_id,
        workspace_id=row.workspace_id,
        provider=row.provider,
        key_hint=row.key_hint,
        status=row.status.value,
        encryption_key_version=row.encryption_key_version,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
        rotated_at=row.rotated_at,
    )


def _profile_response(row: WorkspaceAiProfile) -> PurposeProfileResponse:
    return PurposeProfileResponse(
        profile_id=row.profile_id,
        workspace_id=row.workspace_id,
        purpose=row.purpose,
        provider=row.provider,
        model_id=row.model_id,
        base_url=row.base_url,
        credential_id=row.credential_id,
        parameters=dict(row.parameters),
        status=row.status.value,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _require_ai_settings_manage(
    *,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
) -> None:
    if not may_manage_ai_settings(
        authz_policy=authz_policy,  # type: ignore[arg-type]
        assignments=assignments,  # type: ignore[arg-type]
        workspace_id=caller.workspace_id,
    ):
        raise HTTPException(status_code=403, detail="Forbidden.")


def _require_mutating_csrf(request: Request, x_csrf_token: str | None) -> None:
    settings = get_settings()
    auth = settings.auth
    resolved = resolve_session(
        build_auth_store(settings), auth, request.cookies.get(auth.cookie_name)
    )
    if resolved is None:
        raise HTTPException(status_code=401, detail="Unauthorized.")
    if not require_csrf(x_csrf_token, resolved.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF validation failed")


def _settings_bundle(caller: TrustedCallerDep):
    try:
        return build_workspace_ai_settings(
            get_settings(), workspace_id=caller.workspace_id
        )
    except ConfigurationError as error:
        raise HTTPException(
            status_code=503, detail="Credential vault is unavailable."
        ) from error


def _supported_purposes(provider: str) -> list[str]:
    return [purpose for purpose in _PURPOSES if supports(provider, purpose)]


@router.get(
    "/providers",
    responses=problem_responses(401, 403),
)
def list_providers(
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
) -> list[ProviderSettingsResponse]:
    """Capability metadata + Settings integration readiness (no vault)."""
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    registry = build_provider_settings_integration_registry()
    items: list[ProviderSettingsResponse] = []
    for provider in known_providers():
        caps = capabilities_for(provider)
        items.append(
            ProviderSettingsResponse(
                provider=provider,
                supported_purposes=_supported_purposes(provider),
                custom_base_url=caps.custom_base_url,
                model_discovery=caps.model_discovery,
                parameters=sorted(caps.parameters),
                integration_available=registry.is_available(provider),
            )
        )
    with_no_store(response)
    return items


@router.get(
    "/credentials",
    responses=problem_responses(401, 403, 503),
)
def list_credentials(
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
) -> list[CredentialMetadataResponse]:
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    bundle = _settings_bundle(caller)
    with_no_store(response)
    return [_credential_response(row) for row in bundle.list_credential_summaries.execute()]


@router.get(
    "/credentials/{provider}",
    responses=problem_responses(401, 403, 404, 503),
)
def get_credential(
    provider: str,
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
) -> CredentialMetadataResponse:
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    bundle = _settings_bundle(caller)
    try:
        row = bundle.get_credential_summary.execute(provider)
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Invalid provider.") from error
    if row is None:
        raise HTTPException(status_code=404, detail="Not found.")
    with_no_store(response)
    return _credential_response(row)


@router.post(
    "/credentials/{provider}",
    status_code=201,
    responses=problem_responses(400, 401, 403, 409, 422, 503),
)
def create_credential(
    provider: str,
    body: CredentialSecretBody,
    request: Request,
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> CredentialMetadataResponse:
    _require_mutating_csrf(request, x_csrf_token)
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    bundle = _settings_bundle(caller)
    from application.providers.credentials import CreateWorkspaceCredentialRequest

    try:
        row = bundle.create_credential.execute(
            CreateWorkspaceCredentialRequest(
                provider=provider,
                plaintext_secret=body.secret.get_secret_value(),
                created_by=caller.principal.user_id,
            )
        )
    except CredentialConflictError as error:
        raise HTTPException(status_code=409, detail="Conflict.") from error
    except (UnknownProviderError, ValueError) as error:
        raise HTTPException(status_code=422, detail="Invalid credential.") from error
    with_no_store(response)
    return _credential_response(row)


@router.post(
    "/credentials/{provider}/rotate",
    responses=problem_responses(400, 401, 403, 404, 422, 503),
)
def rotate_credential(
    provider: str,
    body: CredentialSecretBody,
    request: Request,
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> CredentialMetadataResponse:
    _require_mutating_csrf(request, x_csrf_token)
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    bundle = _settings_bundle(caller)
    try:
        row = bundle.rotate_credential.execute(
            provider=provider,
            plaintext_secret=body.secret.get_secret_value(),
        )
    except CredentialNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Invalid credential.") from error
    with_no_store(response)
    return _credential_response(row)


@router.post(
    "/credentials/{provider}/disable",
    responses=problem_responses(401, 403, 404, 503),
)
def disable_credential(
    provider: str,
    request: Request,
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> CredentialMetadataResponse:
    _require_mutating_csrf(request, x_csrf_token)
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    bundle = _settings_bundle(caller)
    try:
        row = bundle.disable_credential.execute(provider)
    except CredentialNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Invalid provider.") from error
    with_no_store(response)
    return _credential_response(row)


@router.post(
    "/credentials/{provider}/revoke",
    responses=problem_responses(401, 403, 404, 503),
)
def revoke_credential(
    provider: str,
    request: Request,
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> CredentialMetadataResponse:
    _require_mutating_csrf(request, x_csrf_token)
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    bundle = _settings_bundle(caller)
    try:
        row = bundle.revoke_credential.execute(provider)
    except CredentialNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Invalid provider.") from error
    with_no_store(response)
    return _credential_response(row)


@router.post(
    "/credentials/{provider}/test",
    responses=problem_responses(401, 403, 404, 409, 503),
)
def test_credential(
    provider: str,
    request: Request,
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> CredentialTestResponse:
    _require_mutating_csrf(request, x_csrf_token)
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    bundle = _settings_bundle(caller)
    try:
        outcome = bundle.test_credential.execute(provider)
    except CredentialInactiveError as error:
        raise HTTPException(
            status_code=409, detail="Credential is not active."
        ) from error
    except CredentialNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Invalid provider.") from error
    with_no_store(response)
    return CredentialTestResponse(outcome=outcome.to_json())  # type: ignore[arg-type]


@router.get(
    "/profiles",
    responses=problem_responses(401, 403, 503),
)
def list_profiles(
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
) -> list[PurposeProfileResponse]:
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    bundle = _settings_bundle(caller)
    with_no_store(response)
    return [_profile_response(row) for row in bundle.list_profiles.execute()]


@router.put(
    "/profiles/{purpose}",
    responses=problem_responses(400, 401, 403, 404, 422, 503),
)
def put_profile(
    purpose: str,
    body: PurposeProfileBody,
    request: Request,
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> PurposeProfileResponse:
    _require_mutating_csrf(request, x_csrf_token)
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    bundle = _settings_bundle(caller)
    try:
        row = bundle.activate_profile.execute(
            ActivateWorkspaceAiProfileRequest(
                purpose=purpose,
                provider=body.provider,
                model_id=body.model_id,
                base_url=body.base_url,
                credential_id=body.credential_id,
                parameters=body.parameters,
            )
        )
    except ProfileNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    except (
        ProfileActivationError,
        ProfileValidationError,
        ProfileCredentialError,
        ValueError,
    ) as error:
        raise HTTPException(status_code=422, detail="Invalid profile.") from error
    with_no_store(response)
    return _profile_response(row)


@router.post(
    "/profiles/{purpose}/disable",
    responses=problem_responses(401, 403, 404, 503),
)
def disable_profile(
    purpose: str,
    request: Request,
    response: Response,
    caller: TrustedCallerDep,
    authz_policy: AuthorizationPolicyDep,
    assignments: RoleAssignmentsDep,
    x_csrf_token: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> PurposeProfileResponse:
    _require_mutating_csrf(request, x_csrf_token)
    _require_ai_settings_manage(
        caller=caller, authz_policy=authz_policy, assignments=assignments
    )
    bundle = _settings_bundle(caller)
    try:
        row = bundle.disable_profile.execute(purpose)
    except ProfileNotFoundError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    except (ProfileValidationError, ValueError) as error:
        raise HTTPException(status_code=422, detail="Invalid purpose.") from error
    with_no_store(response)
    return _profile_response(row)
