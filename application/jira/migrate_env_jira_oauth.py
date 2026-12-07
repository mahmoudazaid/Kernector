"""Fill-gaps migration of env Jira OAuth app settings into deployment store (#570)."""

from __future__ import annotations

from dataclasses import dataclass

from application.jira.oauth_app_settings import (
    ACTOR_SYSTEM_JIRA_OAUTH,
    oauth_credential_provider,
)
from domain.jira.oauth_app import JiraOAuthAppConfig, JiraOAuthAppEdition
from domain.jira.ports import JiraOAuthAppStore
from domain.providers.credentials import key_hint_for_secret, new_credential_id
from domain.providers.ports import DeploymentCredentialStore

__all__ = [
    "ACTOR_MIGRATE_ENV_JIRA_OAUTH",
    "EnvJiraOAuthEditionInput",
    "EnvJiraOAuthMigrationInput",
    "MigrateEnvJiraOAuthError",
    "MigrateEnvJiraOAuthResult",
    "MigrateEnvJiraOAuthToDeployment",
]

ACTOR_MIGRATE_ENV_JIRA_OAUTH = "system:migrate-env-jira-oauth"


class MigrateEnvJiraOAuthError(Exception):
    """Fail-closed migration error (non-secret message)."""


@dataclass(frozen=True, slots=True)
class EnvJiraOAuthEditionInput:
    client_id: str | None
    client_secret: str | None
    redirect_uri: str | None
    frontend_redirect: str | None


@dataclass(frozen=True, slots=True)
class EnvJiraOAuthMigrationInput:
    vault_configured: bool
    cloud: EnvJiraOAuthEditionInput | None
    data_center: EnvJiraOAuthEditionInput | None


@dataclass(frozen=True, slots=True)
class MigrateEnvJiraOAuthResult:
    skipped: bool = False
    skip_reason: str | None = None
    cloud_inserted: bool = False
    cloud_skip_reason: str | None = None
    data_center_inserted: bool = False
    data_center_skip_reason: str | None = None


def _complete_edition(raw: EnvJiraOAuthEditionInput | None) -> tuple[str, str, str, str] | None:
    if raw is None:
        return None
    client_id = (raw.client_id or "").strip()
    secret = (raw.client_secret or "").strip()
    redirect = (raw.redirect_uri or "").strip()
    frontend = (raw.frontend_redirect or "").strip()
    if not client_id or not secret or not redirect or not frontend:
        return None
    return client_id, secret, redirect, frontend


def _now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class MigrateEnvJiraOAuthToDeployment:
    app_store: JiraOAuthAppStore
    credential_store: DeploymentCredentialStore

    def execute(self, source: EnvJiraOAuthMigrationInput) -> MigrateEnvJiraOAuthResult:
        if not source.vault_configured:
            return MigrateEnvJiraOAuthResult(
                skipped=True,
                skip_reason="skipped: credential vault is not configured",
            )
        cloud_inserted, cloud_skip = self._migrate_edition("cloud", source.cloud)
        dc_inserted, dc_skip = self._migrate_edition("data_center", source.data_center)
        return MigrateEnvJiraOAuthResult(
            cloud_inserted=cloud_inserted,
            cloud_skip_reason=cloud_skip,
            data_center_inserted=dc_inserted,
            data_center_skip_reason=dc_skip,
        )

    def _migrate_edition(
        self,
        edition: JiraOAuthAppEdition,
        raw: EnvJiraOAuthEditionInput | None,
    ) -> tuple[bool, str | None]:
        existing = self.app_store.get(edition)
        if existing is not None and (
            existing.credential_id is not None
            or existing.client_id
            or existing.redirect_uri
            or existing.frontend_redirect
        ):
            return False, f"{edition}: skipped: saved settings present"
        complete = _complete_edition(raw)
        if complete is None:
            if raw is None:
                return False, f"{edition}: skipped: env not set"
            return False, f"{edition}: skipped: partial env (all fields required)"
        client_id, secret, redirect, frontend = complete
        provider = oauth_credential_provider(edition)
        active = self.credential_store.get_active(provider)
        if active is not None:
            # Orphaned vault from a failed prior run: link without rotating.
            credential_id = active.credential_id
        else:
            credential_id = new_credential_id()
            try:
                self.credential_store.insert_active(
                    credential_id=credential_id,
                    provider=provider,
                    plaintext_secret=secret,
                    key_hint=key_hint_for_secret(secret),
                    created_by=ACTOR_MIGRATE_ENV_JIRA_OAUTH,
                )
            except Exception as error:
                raise MigrateEnvJiraOAuthError(
                    f"{edition}: could not write OAuth client secret"
                ) from error
        try:
            self.app_store.upsert(
                JiraOAuthAppConfig(
                    edition=edition,
                    client_id=client_id,
                    redirect_uri=redirect,
                    frontend_redirect=frontend,
                    credential_id=credential_id,
                    updated_at=_now_iso(),
                )
            )
        except Exception as error:
            raise MigrateEnvJiraOAuthError(
                f"{edition}: could not write OAuth app settings"
            ) from error
        return True, None


# Keep actor constant importable alongside upsert actor for operators.
_ = ACTOR_SYSTEM_JIRA_OAUTH
