"""Catalog-scoped MCP revoke_all_for_user across workspaces (#454)."""

from __future__ import annotations

from pathlib import Path

from application.mcp_access.profiles import (
    CreateAccessProfile,
    CreateAccessProfileRequest,
)
from domain.mcp_access.models import McpAccessProfileStatus
from domain.project.models import Project
from infrastructure.mcp_access.catalog_revoke import (
    SqlMcpAccessCatalogStore,
)
from infrastructure.mcp_access.sql_store import (
    SqlMcpAccessProfileStore,
    authenticate_access_token,
)
from infrastructure.project.sql_store import SqlProjectStore


def _seed_workspace(
    catalog: Path, workspace_id: str, project_id: str, slug: str
) -> None:
    projects = SqlProjectStore(catalog, workspace_id)
    with projects.transaction() as tx:
        tx.projects.add(Project(project_id, slug, slug, 1))


def test_revoke_all_for_user_revokes_across_workspaces(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite"
    _seed_workspace(catalog, "ws-a", "prj_a", "alpha")
    _seed_workspace(catalog, "ws-b", "prj_b", "beta")
    store_a = SqlMcpAccessProfileStore(catalog, "ws-a")
    store_b = SqlMcpAccessProfileStore(catalog, "ws-b")
    created_a = CreateAccessProfile(store=store_a).execute(
        CreateAccessProfileRequest(
            user_id="usr_alice", project_id="prj_a", name="a"
        )
    )
    created_b = CreateAccessProfile(store=store_b).execute(
        CreateAccessProfileRequest(
            user_id="usr_alice", project_id="prj_b", name="b"
        )
    )
    other = CreateAccessProfile(store=store_a).execute(
        CreateAccessProfileRequest(
            user_id="usr_bob", project_id="prj_a", name="bob"
        )
    )

    catalog_store = SqlMcpAccessCatalogStore(catalog)
    revoked = catalog_store.revoke_all_for_user("usr_alice")
    assert revoked == 2

    assert authenticate_access_token(catalog, created_a.plaintext_token) is None
    assert authenticate_access_token(catalog, created_b.plaintext_token) is None
    assert authenticate_access_token(catalog, other.plaintext_token) is not None

    loaded_a = store_a.get(created_a.profile.profile_id)
    loaded_b = store_b.get(created_b.profile.profile_id)
    assert loaded_a is not None and loaded_a.status == McpAccessProfileStatus.REVOKED
    assert loaded_b is not None and loaded_b.status == McpAccessProfileStatus.REVOKED


def test_revoke_all_for_user_is_idempotent(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite"
    _seed_workspace(catalog, "ws-a", "prj_a", "alpha")
    store = SqlMcpAccessProfileStore(catalog, "ws-a")
    CreateAccessProfile(store=store).execute(
        CreateAccessProfileRequest(
            user_id="usr_alice", project_id="prj_a", name="a"
        )
    )
    catalog_store = SqlMcpAccessCatalogStore(catalog)
    assert catalog_store.revoke_all_for_user("usr_alice") == 1
    assert catalog_store.revoke_all_for_user("usr_alice") == 0


def test_revoke_all_for_user_no_profiles_returns_zero(tmp_path: Path) -> None:
    catalog = tmp_path / "catalog.sqlite"
    _seed_workspace(catalog, "ws-a", "prj_a", "alpha")
    catalog_store = SqlMcpAccessCatalogStore(catalog)
    assert catalog_store.revoke_all_for_user("usr_nobody") == 0
