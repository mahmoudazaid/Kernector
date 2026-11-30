"""Ports for workspace AI credential vault and purpose profiles (#461/#463/#465)."""

from __future__ import annotations

from typing import Mapping, Protocol

from domain.providers.capabilities import Purpose
from domain.providers.credentials import WorkspaceCredential
from domain.providers.probe import ProbeOutcome
from domain.providers.profiles import ProfileStatus, WorkspaceAiProfile


class CredentialStore(Protocol):
    """Workspace-bound credential persistence (metadata + encrypted writes)."""

    def insert_active(
        self,
        *,
        credential_id: str,
        provider: str,
        plaintext_secret: str,
        key_hint: str,
        created_by: str,
    ) -> WorkspaceCredential:
        """Insert an active credential; encrypts *plaintext_secret* at rest."""
        ...

    def replace_active_secret(
        self, provider: str, plaintext_secret: str, *, key_hint: str
    ) -> WorkspaceCredential:
        """Overwrite the active secret without setting ``rotated_at``."""
        ...

    def rotate_active_secret(
        self, provider: str, plaintext_secret: str, *, key_hint: str
    ) -> WorkspaceCredential:
        """Overwrite the active secret and set ``rotated_at``."""
        ...

    def disable_active(self, provider: str) -> WorkspaceCredential:
        """Transition the active credential to disabled."""
        ...

    def revoke_active(self, provider: str) -> WorkspaceCredential:
        """Transition the active credential to revoked."""
        ...

    def get_active(self, provider: str) -> WorkspaceCredential | None:
        """Return metadata for the active credential for *provider*, if any."""
        ...

    def get(self, credential_id: str) -> WorkspaceCredential | None:
        """Return metadata for *credential_id* in this workspace, if any."""
        ...

    def list(self) -> tuple[WorkspaceCredential, ...]:
        """Return all credential metadata rows for this workspace."""
        ...


class CredentialSecretReveal(Protocol):
    """Narrow decrypt boundary for provider-call materialization (#462/#463)."""

    def reveal_active_secret(self, provider: str) -> str:
        """Return plaintext for the active credential, or raise if unavailable."""
        ...


class CredentialProbe(Protocol):
    """Provider-call boundary that validates a plaintext secret (#465).

    Implementations must not log, retain, or echo *plaintext_secret*.
    """

    def probe(self, provider: str, plaintext_secret: str) -> ProbeOutcome:
        """Return whether *plaintext_secret* works for *provider*."""
        ...


class ProfileStore(Protocol):
    """Workspace-bound non-secret AI purpose profile persistence (#463)."""

    def upsert(
        self,
        *,
        profile_id: str,
        purpose: Purpose,
        provider: str,
        model_id: str,
        base_url: str | None,
        credential_id: str | None,
        parameters: Mapping[str, object],
        status: ProfileStatus,
    ) -> WorkspaceAiProfile:
        """Insert or update the single profile for *purpose* in this workspace.

        When a row already exists for the purpose, ``profile_id`` and
        ``created_at`` are preserved; only mutable fields are updated.
        """
        ...

    def get(self, purpose: Purpose) -> WorkspaceAiProfile | None:
        """Return the profile for *purpose*, if any."""
        ...

    def get_by_id(self, profile_id: str) -> WorkspaceAiProfile | None:
        """Return metadata for *profile_id* in this workspace, if any."""
        ...

    def list(self) -> tuple[WorkspaceAiProfile, ...]:
        """Return all purpose profiles for this workspace."""
        ...

    def disable(self, purpose: Purpose) -> WorkspaceAiProfile:
        """Transition the profile for *purpose* to disabled."""
        ...
