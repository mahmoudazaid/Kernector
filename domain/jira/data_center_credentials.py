"""Domain contracts for workspace-scoped Jira Data Center Hub credentials (#452).

Public views and ``repr`` never expose PAT or OAuth token plaintext. Trusted
composition uses :meth:`JiraDataCenterCredential.secrets` / a reveal port for
validation, sync, and refresh only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from domain.errors import DomainValidationError

_MAX_TEXT = 512
_MAX_SECRET = 8192
_REDACTED = "***"

CredentialType = Literal["oauth", "pat"]


def _require_text(value: object, field_name: str, *, max_length: int = _MAX_TEXT) -> str:
    if not isinstance(value, str):
        raise DomainValidationError(
            f"{field_name} must be a string, got {type(value).__name__}"
        )
    text = value.strip()
    if not text:
        raise DomainValidationError(f"{field_name} must be non-empty")
    if len(text) > max_length:
        raise DomainValidationError(
            f"{field_name} must be at most {max_length} characters"
        )
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise DomainValidationError(f"{field_name} must not contain control characters")
    return text


def _require_secret(value: object, field_name: str) -> str:
    return _require_text(value, field_name, max_length=_MAX_SECRET)


class ConnectionStoreDelete:
    """Mutator result that deletes the Hub credential for the targeted workspace."""


DELETE_GRANT = ConnectionStoreDelete()


@dataclass(frozen=True, slots=True)
class JiraDataCenterSite:
    """Live Jira DC site metadata (``serverId``-based ``instance_id``)."""

    instance_id: str
    site_url: str
    name: str

    def __post_init__(self) -> None:
        _require_text(self.instance_id, "instance_id")
        _require_text(self.site_url, "site_url")
        _require_text(self.name, "name")


@dataclass(frozen=True, slots=True)
class JiraDataCenterCredentialView:
    """API/status-facing Hub credential row with no secret fields."""

    credential_type: CredentialType
    configured_instance_id: str
    connector_id: str
    has_secret: bool
    access_token_expires_at: float | None = None
    account_name: str | None = None
    site: JiraDataCenterSite | None = None
    project_keys: tuple[str, ...] = ()
    last_synced_at: str | None = None
    last_sync_new: int | None = None
    last_sync_updated: int | None = None
    last_sync_unchanged: int | None = None
    last_sync_removed: int | None = None
    last_sync_failed: int | None = None
    reauthorization_required: bool = False


@dataclass(frozen=True, slots=True)
class JiraDataCenterCredentialSecrets:
    """Plaintext secrets for trusted composition reveal only (redacted ``repr``)."""

    access_token: str | None = None
    refresh_token: str | None = None
    pat: str | None = None

    def __repr__(self) -> str:
        return (
            "JiraDataCenterCredentialSecrets("
            f"access_token='{_REDACTED}', refresh_token='{_REDACTED}', "
            f"pat='{_REDACTED}')"
        )


@dataclass(frozen=True, slots=True)
class JiraDataCenterCredential:
    """Persisted Hub credential plus selection/sync metadata (no secrets in ``repr``).

    Workspace identity is a store method key, not a DTO field.
    ``configured_instance_id`` is the admin URL-hash key; ``site.instance_id`` is
    the live ``serverId`` (or client URL fallback) for documents/display.
    """

    credential_type: CredentialType
    configured_instance_id: str
    connector_id: str
    access_token: str | None = None
    refresh_token: str | None = None
    pat: str | None = None
    access_token_expires_at: float | None = None
    account_name: str | None = None
    site: JiraDataCenterSite | None = None
    project_keys: tuple[str, ...] = ()
    last_synced_at: str | None = None
    last_sync_new: int | None = None
    last_sync_updated: int | None = None
    last_sync_unchanged: int | None = None
    last_sync_removed: int | None = None
    last_sync_failed: int | None = None
    reauthorization_required: bool = False

    def __post_init__(self) -> None:
        if self.credential_type not in ("oauth", "pat"):
            raise DomainValidationError("credential_type must be 'oauth' or 'pat'")
        _require_text(self.configured_instance_id, "configured_instance_id")
        _require_text(self.connector_id, "connector_id")
        if self.account_name is not None:
            _require_text(self.account_name, "account_name")
        if self.site is not None and not isinstance(self.site, JiraDataCenterSite):
            raise DomainValidationError("site must be a JiraDataCenterSite")
        if not isinstance(self.project_keys, tuple):
            raise DomainValidationError("project_keys must be a tuple of strings")
        for key in self.project_keys:
            _require_text(key, "project_keys item")
        if not isinstance(self.reauthorization_required, bool):
            raise DomainValidationError("reauthorization_required must be a bool")
        if self.access_token_expires_at is not None and (
            not isinstance(self.access_token_expires_at, (int, float))
            or isinstance(self.access_token_expires_at, bool)
        ):
            raise DomainValidationError("access_token_expires_at must be a number")

        if self.credential_type == "pat":
            if self.access_token is not None:
                raise DomainValidationError(
                    "access_token must be None for pat credentials"
                )
            if self.refresh_token is not None:
                raise DomainValidationError(
                    "refresh_token must be None for pat credentials"
                )
            if self.pat is None and not self.reauthorization_required:
                raise DomainValidationError("pat is required for pat credentials")
            if self.pat is not None:
                _require_secret(self.pat, "pat")
            return

        if self.pat is not None:
            raise DomainValidationError("pat must be None for oauth credentials")
        if self.access_token is not None:
            _require_secret(self.access_token, "access_token")
        if self.refresh_token is not None:
            _require_secret(self.refresh_token, "refresh_token")
        if (
            self.access_token is None
            and self.refresh_token is None
            and not self.reauthorization_required
        ):
            raise DomainValidationError(
                "oauth credentials require tokens unless reauthorization_required"
            )

    def __repr__(self) -> str:
        return (
            "JiraDataCenterCredential("
            f"credential_type='{self.credential_type}', "
            f"configured_instance_id='{self.configured_instance_id}', "
            f"connector_id='{self.connector_id}', "
            f"access_token='{_REDACTED}', refresh_token='{_REDACTED}', "
            f"pat='{_REDACTED}', "
            f"account_name={self.account_name}, site={self.site}, "
            f"project_keys={self.project_keys}, "
            f"reauthorization_required={self.reauthorization_required})"
        )

    def public_view(self) -> JiraDataCenterCredentialView:
        """Return the write-only API/status view (no secret fields)."""
        has_secret = bool(self.access_token or self.refresh_token or self.pat)
        return JiraDataCenterCredentialView(
            credential_type=self.credential_type,
            configured_instance_id=self.configured_instance_id,
            connector_id=self.connector_id,
            has_secret=has_secret,
            access_token_expires_at=self.access_token_expires_at,
            account_name=self.account_name,
            site=self.site,
            project_keys=self.project_keys,
            last_synced_at=self.last_synced_at,
            last_sync_new=self.last_sync_new,
            last_sync_updated=self.last_sync_updated,
            last_sync_unchanged=self.last_sync_unchanged,
            last_sync_removed=self.last_sync_removed,
            last_sync_failed=self.last_sync_failed,
            reauthorization_required=self.reauthorization_required,
        )

    def secrets(self) -> JiraDataCenterCredentialSecrets:
        """Return plaintext secrets for trusted composition only."""
        return JiraDataCenterCredentialSecrets(
            access_token=self.access_token,
            refresh_token=self.refresh_token,
            pat=self.pat,
        )


class JiraDataCenterCredentialReveal(Protocol):
    """Narrow decrypt/reveal boundary for Hub credential materialization (#452)."""

    def reveal(self, workspace_id: str) -> JiraDataCenterCredentialSecrets | None:
        """Return plaintext secrets for *workspace_id*, or ``None`` if absent."""
        ...


@dataclass(frozen=True, slots=True)
class JiraDataCenterOAuthStateBinding:
    """Single-use OAuth state bound to user, workspace, instance, and connector."""

    nonce: str
    user_id: str
    workspace_id: str
    configured_instance_id: str
    connector_id: str
    expires_at: float

    def __post_init__(self) -> None:
        _require_text(self.nonce, "nonce")
        _require_text(self.user_id, "user_id")
        _require_text(self.workspace_id, "workspace_id")
        _require_text(self.configured_instance_id, "configured_instance_id")
        _require_text(self.connector_id, "connector_id")
        if not isinstance(self.expires_at, (int, float)) or self.expires_at <= 0:
            raise DomainValidationError("expires_at must be a positive number")


@dataclass(frozen=True, slots=True)
class JiraDataCenterOAuthConsumedTransaction:
    """Result of consuming Hub OAuth state: connector + PKCE verifier for exchange.

    ``connector_id`` and ``code_verifier`` come only from the server-side row —
    never from client query parameters. ``repr`` redacts the verifier.
    """

    user_id: str
    workspace_id: str
    configured_instance_id: str
    connector_id: str
    code_verifier: str

    def __post_init__(self) -> None:
        _require_text(self.user_id, "user_id")
        _require_text(self.workspace_id, "workspace_id")
        _require_text(self.configured_instance_id, "configured_instance_id")
        _require_text(self.connector_id, "connector_id")
        _require_secret(self.code_verifier, "code_verifier")

    def __repr__(self) -> str:
        return (
            "JiraDataCenterOAuthConsumedTransaction("
            f"user_id='{self.user_id}', workspace_id='{self.workspace_id}', "
            f"configured_instance_id='{self.configured_instance_id}', "
            f"connector_id='{self.connector_id}', code_verifier='{_REDACTED}')"
        )
