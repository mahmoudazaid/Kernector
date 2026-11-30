"""Thin list/disable wrappers for workspace AI purpose profiles (#465)."""

from __future__ import annotations

from domain.providers.capabilities import Purpose
from domain.providers.ports import ProfileStore
from domain.providers.profiles import WorkspaceAiProfile, validate_purpose

__all__ = [
    "DisableWorkspaceAiProfile",
    "ListWorkspaceAiProfiles",
]


class ListWorkspaceAiProfiles:
    """List all purpose profiles for the bound workspace."""

    def __init__(self, *, store: ProfileStore) -> None:
        self._store = store

    def execute(self) -> tuple[WorkspaceAiProfile, ...]:
        return self._store.list()


class DisableWorkspaceAiProfile:
    """Disable the profile for a purpose."""

    def __init__(self, *, store: ProfileStore) -> None:
        self._store = store

    def execute(self, purpose: str) -> WorkspaceAiProfile:
        known: Purpose = validate_purpose(purpose)
        return self._store.disable(known)
