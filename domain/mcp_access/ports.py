"""Ports for MCP access-profile persistence (#324, #454)."""

from __future__ import annotations

from typing import Protocol

from domain.mcp_access.models import McpAccessProfile


class McpAccessProfileStore(Protocol):
    """Workspace-bound store for MCP access profiles."""

    def add(self, profile: McpAccessProfile) -> None:
        """Insert a profile that already has ``token_hash`` set."""
        ...

    def get(self, profile_id: str) -> McpAccessProfile | None: ...

    def list(self) -> tuple[McpAccessProfile, ...]: ...

    def update(self, profile: McpAccessProfile) -> None: ...

    def authenticate(self, plaintext_token: str) -> McpAccessProfile | None:
        """Return the active, non-expired profile for *plaintext_token*, or None."""
        ...

    def project_exists(self, project_id: str) -> bool:
        """True when *project_id* exists in this workspace."""
        ...


class McpAccessCatalogStore(Protocol):
    """Catalog-scoped MCP access operations spanning every workspace (#454)."""

    def revoke_all_for_user(self, user_id: str) -> int:
        """Revoke every non-revoked profile for *user_id* across workspaces.

        Idempotent: already-revoked rows are skipped. Returns the number of
        profiles newly marked revoked.
        """
        ...
