"""Current credential summary projection for Workspace AI Settings (#465)."""

from __future__ import annotations

from domain.providers.capabilities import capabilities_for
from domain.providers.credentials import CredentialStatus, WorkspaceCredential
from domain.providers.ports import CredentialStore

__all__ = [
    "GetCurrentCredentialSummary",
    "ListCurrentCredentialSummaries",
    "current_summary_for_provider",
    "project_current_summaries",
]


def project_current_summaries(
    rows: tuple[WorkspaceCredential, ...],
) -> tuple[WorkspaceCredential, ...]:
    """Return one current metadata summary per provider.

    Active wins when present; otherwise the most recently updated
    disabled/revoked row. History is not exposed.
    """
    by_provider: dict[str, list[WorkspaceCredential]] = {}
    for row in rows:
        by_provider.setdefault(row.provider, []).append(row)

    summaries: list[WorkspaceCredential] = []
    for provider in sorted(by_provider):
        group = by_provider[provider]
        active = [row for row in group if row.status == CredentialStatus.ACTIVE]
        if active:
            # Prefer the newest active if multiple somehow exist.
            summaries.append(max(active, key=lambda row: row.updated_at))
            continue
        terminal = [
            row
            for row in group
            if row.status in (CredentialStatus.DISABLED, CredentialStatus.REVOKED)
        ]
        if terminal:
            summaries.append(max(terminal, key=lambda row: row.updated_at))
    return tuple(summaries)


def current_summary_for_provider(
    store: CredentialStore, provider: str
) -> WorkspaceCredential | None:
    """Return the current summary for *provider*, or ``None``."""
    known = _require_provider(provider)
    for summary in project_current_summaries(store.list()):
        if summary.provider == known:
            return summary
    return None


class ListCurrentCredentialSummaries:
    """List one current metadata summary per provider."""

    def __init__(self, *, store: CredentialStore) -> None:
        self._store = store

    def execute(self) -> tuple[WorkspaceCredential, ...]:
        return project_current_summaries(self._store.list())


class GetCurrentCredentialSummary:
    """Get the current metadata summary for one provider."""

    def __init__(self, *, store: CredentialStore) -> None:
        self._store = store

    def execute(self, provider: str) -> WorkspaceCredential | None:
        return current_summary_for_provider(self._store, provider)


def _require_provider(provider: str) -> str:
    raw = provider.strip() if isinstance(provider, str) else ""
    if not raw:
        raise ValueError("provider must be non-blank")
    capabilities_for(raw)
    return raw
