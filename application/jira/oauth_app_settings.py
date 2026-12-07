"""Upsert and resolve deployment Jira OAuth application settings (#570)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from application.errors import ApplicationValidationError, JiraOAuthAppNotConfiguredError
from domain.jira.oauth_app import (
    JiraOAuthAppConfig,
    JiraOAuthAppEdition,
    JiraOAuthCredentialStatus,
    ResolvedJiraOAuthApp,
    SafeJiraOAuthAppView,
    safe_jira_oauth_app_view,
)
from domain.jira.ports import JiraOAuthAppStore
from domain.providers.credentials import (
    CredentialStatus,
    key_hint_for_secret,
    new_credential_id,
)
from domain.providers.ports import DeploymentCredentialSecretReveal, DeploymentCredentialStore

__all__ = [
    "ACTOR_SYSTEM_JIRA_OAUTH",
    "JIRA_OAUTH_CREDENTIAL_PROVIDERS",
    "UpsertJiraOAuthAppRequest",
    "UpsertJiraOAuthAppSettings",
    "get_safe_jira_oauth_app_view",
    "list_safe_jira_oauth_app_views",
    "oauth_credential_provider",
    "resolve_jira_oauth_app",
]

ACTOR_SYSTEM_JIRA_OAUTH = "system:jira-oauth-app"
JIRA_OAUTH_CREDENTIAL_PROVIDERS: dict[JiraOAuthAppEdition, str] = {
    "cloud": "jira_oauth_cloud",
    "data_center": "jira_oauth_data_center",
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def oauth_credential_provider(edition: JiraOAuthAppEdition) -> str:
    return JIRA_OAUTH_CREDENTIAL_PROVIDERS[edition]


@dataclass(frozen=True, slots=True)
class UpsertJiraOAuthAppRequest:
    edition: JiraOAuthAppEdition
    client_id: str
    redirect_uri: str
    frontend_redirect: str
    client_secret: str | None
    actor_user_id: str


def _credential_status(
    credential_store: DeploymentCredentialStore,
    credential_id: str | None,
    *,
    edition: JiraOAuthAppEdition,
) -> tuple[JiraOAuthCredentialStatus, str | None]:
    if credential_id is None:
        return "missing", None
    meta = credential_store.get(credential_id)
    if meta is None:
        return "missing", None
    if meta.provider != oauth_credential_provider(edition):
        return "missing", None
    status = meta.status.value if isinstance(meta.status, CredentialStatus) else str(meta.status)
    if status not in {"active", "disabled", "revoked"}:
        return "missing", None
    return status, meta.key_hint if status == "active" else None  # type: ignore[return-value]


def _is_complete(
    config: JiraOAuthAppConfig | None,
    credential_status: JiraOAuthCredentialStatus,
) -> bool:
    return (
        config is not None
        and bool(config.client_id)
        and bool(config.redirect_uri)
        and bool(config.frontend_redirect)
        and credential_status == "active"
        and config.credential_id is not None
    )


def get_safe_jira_oauth_app_view(
    app_store: JiraOAuthAppStore,
    credential_store: DeploymentCredentialStore,
    *,
    edition: JiraOAuthAppEdition,
) -> SafeJiraOAuthAppView:
    config = app_store.get(edition)
    status, hint = _credential_status(
        credential_store,
        None if config is None else config.credential_id,
        edition=edition,
    )
    return safe_jira_oauth_app_view(
        config,
        edition=edition,
        credential_status=status,
        credential_key_hint=hint,
        complete=_is_complete(config, status),
    )


def list_safe_jira_oauth_app_views(
    app_store: JiraOAuthAppStore,
    credential_store: DeploymentCredentialStore,
) -> tuple[SafeJiraOAuthAppView, SafeJiraOAuthAppView]:
    return (
        get_safe_jira_oauth_app_view(app_store, credential_store, edition="cloud"),
        get_safe_jira_oauth_app_view(
            app_store, credential_store, edition="data_center"
        ),
    )


def resolve_jira_oauth_app(
    app_store: JiraOAuthAppStore,
    reveal: DeploymentCredentialSecretReveal,
    *,
    edition: JiraOAuthAppEdition,
) -> ResolvedJiraOAuthApp:
    """Return complete runtime OAuth app settings or fail closed (#570)."""
    config = app_store.get(edition)
    if config is None or config.credential_id is None:
        raise JiraOAuthAppNotConfiguredError(
            "Configure the Jira OAuth application in System Settings before continuing."
        )
    try:
        secret = reveal.reveal_credential(
            config.credential_id,
            expected_provider=oauth_credential_provider(edition),
        )
    except Exception as error:
        raise JiraOAuthAppNotConfiguredError(
            "Configure the Jira OAuth application in System Settings before continuing."
        ) from error
    if not secret.strip():
        raise JiraOAuthAppNotConfiguredError(
            "Configure the Jira OAuth application in System Settings before continuing."
        )
    return ResolvedJiraOAuthApp(
        edition=edition,
        client_id=config.client_id,
        client_secret=secret,
        redirect_uri=config.redirect_uri,
        frontend_redirect=config.frontend_redirect,
    )


@dataclass(frozen=True, slots=True)
class UpsertJiraOAuthAppSettings:
    """Create or update one edition's OAuth app (optional secret keep-on-omit)."""

    app_store: JiraOAuthAppStore
    credential_store: DeploymentCredentialStore
    reveal: DeploymentCredentialSecretReveal

    def __call__(self, request: UpsertJiraOAuthAppRequest) -> SafeJiraOAuthAppView:
        if request.edition not in {"cloud", "data_center"}:
            raise ApplicationValidationError("edition must be cloud or data_center")
        client_id = request.client_id.strip()
        redirect_uri = request.redirect_uri.strip()
        frontend_redirect = request.frontend_redirect.strip()
        if not client_id or not redirect_uri or not frontend_redirect:
            raise ApplicationValidationError(
                "client_id, redirect_uri, and frontend_redirect are required"
            )
        actor = request.actor_user_id.strip()
        if not actor:
            raise ApplicationValidationError("actor_user_id is required")

        existing = self.app_store.get(request.edition)
        provider = oauth_credential_provider(request.edition)
        secret = request.client_secret
        if secret is not None:
            secret = secret.strip()
            if not secret:
                raise ApplicationValidationError("client_secret must be non-empty when provided")

        credential_id: str | None
        if secret is not None:
            hint = key_hint_for_secret(secret)
            active = self.credential_store.get_active(provider)
            if active is None:
                credential_id = new_credential_id()
                self.credential_store.insert_active(
                    credential_id=credential_id,
                    provider=provider,
                    plaintext_secret=secret,
                    key_hint=hint,
                    created_by=actor,
                )
            else:
                credential_id = active.credential_id
                self.credential_store.rotate_active_secret(
                    provider, secret, key_hint=hint
                )
        else:
            if existing is None or existing.credential_id is None:
                raise ApplicationValidationError(
                    "client_secret is required when creating Jira OAuth app settings"
                )
            credential_id = existing.credential_id
            meta = self.credential_store.get(credential_id)
            if meta is None or meta.status != CredentialStatus.ACTIVE:
                raise ApplicationValidationError(
                    "client_secret is required when no active secret exists"
                )

        config = JiraOAuthAppConfig(
            edition=request.edition,
            client_id=client_id,
            redirect_uri=redirect_uri,
            frontend_redirect=frontend_redirect,
            credential_id=credential_id,
            updated_at=_now_iso(),
        )
        self.app_store.upsert(config)
        return get_safe_jira_oauth_app_view(
            self.app_store, self.credential_store, edition=request.edition
        )
