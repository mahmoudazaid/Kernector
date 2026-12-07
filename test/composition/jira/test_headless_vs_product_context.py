"""Seam 6: product without trusted context fails; explicit headless may use env (#569)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from application.errors import JiraEditionNotSelectedError
from composition.xray_export.wiring import build_xray_importer
from infrastructure.config import XraySettings, load_settings
from test.composition.jira.jira_fakes import DEFAULT_WORKSPACE_ID, dc_settings


def test_product_importer_fails_closed_despite_valid_legacy_env(
    tmp_path: Path,
) -> None:
    """Valid JIRA_DC_* in settings does not authorize a product path without edition."""
    settings = dc_settings(load_settings(), tmp_path, token="env-and-hub-token")
    # Clear Hub edition so product routing has no workspace config.
    from domain.jira.workspace_config import WorkspaceJiraConfig
    from infrastructure.connectors.jira.sql_workspace_config import (
        SqlWorkspaceJiraConfigStore,
    )

    path = settings.document_catalog.sql_path
    assert path is not None
    store = SqlWorkspaceJiraConfigStore(path)
    existing = store.get(DEFAULT_WORKSPACE_ID)
    assert existing is not None
    store.save(
        WorkspaceJiraConfig(
            workspace_id=DEFAULT_WORKSPACE_ID,
            edition=None,
            base_url=None,
            url_provenance=None,
            version=existing.version,
        ),
        expected_version=existing.version,
    )
    settings = replace(
        settings,
        xray=XraySettings(
            deployment="cloud",
            project_key="QA",
            client_id="id",
            client_secret="secret",
        ),
    )

    with pytest.raises(JiraEditionNotSelectedError):
        build_xray_importer(settings, workspace_id=DEFAULT_WORKSPACE_ID)


def test_explicit_headless_env_composition_still_callable(tmp_path: Path) -> None:
    """Documented headless path may still read process DC settings."""
    from composition.jira import data_center as env_dc

    settings = dc_settings(load_settings(), tmp_path, token="headless-pat")
    # Env composition module remains importable and does not use Hub edition.
    assert hasattr(env_dc, "status")
    source = Path(env_dc.__file__).read_text(encoding="utf-8")
    assert "resolve_workspace_jira_edition" not in source
    assert settings.jira_data_center is not None
    assert settings.jira_data_center.token == "headless-pat"
