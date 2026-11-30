"""Test an active workspace AI credential via CredentialProbe (#465)."""

from __future__ import annotations

from domain.providers.capabilities import capabilities_for
from domain.providers.credentials import CredentialStatus
from domain.providers.errors import CredentialInactiveError, CredentialNotFoundError
from domain.providers.ports import (
    CredentialProbe,
    CredentialSecretReveal,
    CredentialStore,
)
from domain.providers.probe import ProbeOutcome

__all__ = ["TestWorkspaceCredential"]


class TestWorkspaceCredential:
    """Reveal the active secret only to call *probe*; never return the secret."""

    __test__ = False  # not a pytest test class

    def __init__(
        self,
        *,
        store: CredentialStore,
        reveal: CredentialSecretReveal,
        probe: CredentialProbe,
    ) -> None:
        self._store = store
        self._reveal = reveal
        self._probe = probe

    def execute(self, provider: str) -> ProbeOutcome:
        known = _require_provider(provider)
        active = self._store.get_active(known)
        if active is not None:
            secret = self._reveal.reveal_active_secret(known)
            try:
                return self._probe.probe(known, secret)
            finally:
                secret = ""  # noqa: F841 — drop local reference promptly
        # No active credential: surface current terminal summary as typed conflict.
        current = _current_summary_for_provider(self._store, known)
        if current is None:
            raise CredentialNotFoundError("credential not found")
        if current.status in (CredentialStatus.DISABLED, CredentialStatus.REVOKED):
            raise CredentialInactiveError(
                f"credential is {current.status.value}"
            )
        raise CredentialNotFoundError("credential not found")


def _require_provider(provider: str) -> str:
    raw = provider.strip() if isinstance(provider, str) else ""
    if not raw:
        raise ValueError("provider must be non-blank")
    capabilities_for(raw)
    return raw


def _current_summary_for_provider(
    store: CredentialStore, provider: str
):
    from application.providers.credential_summary import current_summary_for_provider

    return current_summary_for_provider(store, provider)
