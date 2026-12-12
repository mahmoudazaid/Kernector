"""Shrink-only provisional allowlist for legacy workspace_id identity (ADR 0006 / #598)."""

from __future__ import annotations

from pathlib import Path

import pytest

from test.architecture.legacy_workspace_id_scan import find_legacy_workspace_id_modules

REPO_ROOT = Path(__file__).resolve().parents[2]
ADR = "docs/adr/0006-workspace-scope-identity.md"

# Inventory seeded for #592. May only shrink; #598 empties this set.
PROVISIONAL_LEGACY_WORKSPACE_ID_ALLOWLIST: frozenset[str] = frozenset(
    {
        "application/auth/create_workspace.py",
        "composition/artifact/container.py",
        "composition/auth/__init__.py",
        "composition/chat/short_term_memory.py",
        "composition/container.py",
        "composition/documents.py",
        "composition/evaluate.py",
        "composition/google_drive/connection.py",
        "composition/google_drive/sync.py",
        "composition/jira/cloud.py",
        "composition/mcp/settings.py",
        "composition/mcp_access/container.py",
        "composition/project/assemble.py",
        "composition/project/container.py",
        "composition/providers/stores.py",
        "composition/relationship/container.py",
        "composition/sqlite_migrate/chroma_workspace.py",
        "composition/test_design/github_source.py",
        "domain/auth/workspace_validation.py",
        "infrastructure/artifact/sql_index.py",
        "infrastructure/auth/sql_store.py",
        "infrastructure/catalog/sql_catalog.py",
        "infrastructure/catalog/sql_source_identities.py",
        "infrastructure/catalog/workspace.py",
        "infrastructure/config.py",
        "infrastructure/connectors/github/sql_oauth.py",
        "infrastructure/connectors/google_drive/sql_oauth.py",
        "infrastructure/connectors/jira/sql_data_center_credentials.py",
        "infrastructure/connectors/jira/sql_oauth.py",
        "infrastructure/connectors/jira/sql_workspace_config.py",
        "infrastructure/feedback/sql_repository.py",
        "infrastructure/mcp_access/sql_store.py",
        "infrastructure/project/sql_store.py",
        "infrastructure/providers/promote_deployment_ai_repo.py",
        "infrastructure/providers/sql_profiles.py",
        "infrastructure/providers/sql_reveal.py",
        "infrastructure/providers/sql_store.py",
        "infrastructure/relationship/sql_store.py",
        "infrastructure/vectorstore/workspace_path.py",
        "infrastructure/workspace_store/sql_store.py",
    }
)


def test_no_new_legacy_workspace_id_identity_modules() -> None:
    """New production modules must not adopt legacy workspace_id validators."""
    found = find_legacy_workspace_id_modules(REPO_ROOT)
    unexpected = found - PROVISIONAL_LEGACY_WORKSPACE_ID_ALLOWLIST
    assert not unexpected, (
        f"New legacy workspace_id identity usage (see {ADR}); "
        f"migrate to workspace_uuid/slug or justify allowlist change: {sorted(unexpected)}"
    )


def test_legacy_workspace_id_allowlist_subset_of_reality() -> None:
    """Allowlist may only shrink; every entry must still be a live hit."""
    found = find_legacy_workspace_id_modules(REPO_ROOT)
    stale = PROVISIONAL_LEGACY_WORKSPACE_ID_ALLOWLIST - found
    assert PROVISIONAL_LEGACY_WORKSPACE_ID_ALLOWLIST <= found, (
        f"Remove migrated module(s) from PROVISIONAL_LEGACY_WORKSPACE_ID_ALLOWLIST "
        f"(see {ADR} / #598): {sorted(stale)}"
    )


def test_legacy_workspace_id_allowlist_ratchet() -> None:
    """Pinned ceiling; lower this bound as #598 drains entries."""
    assert len(PROVISIONAL_LEGACY_WORKSPACE_ID_ALLOWLIST) <= 40


def test_fixture_new_hit_outside_allowlist_fails(tmp_path: Path) -> None:
    """A module that newly imports require_workspace_id is reported."""
    (tmp_path / "application").mkdir()
    offender = tmp_path / "application" / "new_legacy_user.py"
    offender.write_text(
        "from infrastructure.catalog.workspace import require_workspace_id\n"
        "\n"
        "def bind(raw: str) -> str:\n"
        "    return require_workspace_id(raw)\n",
        encoding="utf-8",
    )
    found = find_legacy_workspace_id_modules(tmp_path, layers=("application",))
    assert "application/new_legacy_user.py" in found
    assert found - PROVISIONAL_LEGACY_WORKSPACE_ID_ALLOWLIST


def test_fixture_wrapper_attribute_edge_detected(tmp_path: Path) -> None:
    (tmp_path / "composition").mkdir()
    path = tmp_path / "composition" / "via_wrapper.py"
    path.write_text(
        "def run(container, settings):\n"
        "    return container._require_workspace_id(settings)\n",
        encoding="utf-8",
    )
    found = find_legacy_workspace_id_modules(tmp_path, layers=("composition",))
    assert "composition/via_wrapper.py" in found


def test_fixture_duplicate_error_only_not_identity(tmp_path: Path) -> None:
    (tmp_path / "infrastructure").mkdir()
    path = tmp_path / "infrastructure" / "store.py"
    path.write_text(
        "from domain.auth.workspace_validation import DuplicateWorkspaceError\n"
        "\n"
        "def boom() -> None:\n"
        "    raise DuplicateWorkspaceError('x')\n",
        encoding="utf-8",
    )
    found = find_legacy_workspace_id_modules(tmp_path, layers=("infrastructure",))
    assert found == frozenset()


def test_fixture_package_import_from_defining_module(tmp_path: Path) -> None:
    (tmp_path / "application").mkdir()
    path = tmp_path / "application" / "via_package.py"
    path.write_text(
        "from domain.auth import workspace_validation\n"
        "\n"
        "def bind(raw: str) -> str:\n"
        "    return workspace_validation.accepted_workspace_id(raw)\n",
        encoding="utf-8",
    )
    found = find_legacy_workspace_id_modules(tmp_path, layers=("application",))
    assert "application/via_package.py" in found


def test_fixture_import_defining_module_alias(tmp_path: Path) -> None:
    (tmp_path / "application").mkdir()
    path = tmp_path / "application" / "via_module_import.py"
    path.write_text(
        "import domain.auth.workspace_validation as wv\n"
        "\n"
        "def bind(raw: str) -> str:\n"
        "    return wv.accepted_workspace_id(raw)\n",
        encoding="utf-8",
    )
    found = find_legacy_workspace_id_modules(tmp_path, layers=("application",))
    assert "application/via_module_import.py" in found
