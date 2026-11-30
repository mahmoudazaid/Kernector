"""Workspace isolation for Jira Cloud OAuth grants (#451)."""

from __future__ import annotations

from pathlib import Path

from composition.jira.cloud import (
    WorkspaceBoundJiraGrantStore,
    disconnect_jira_oauth,
)
from infrastructure.config import load_settings
from infrastructure.connectors.jira.sql_oauth import SqlJiraOAuthGrantStore
from test.composition.jira.jira_fakes import connection, jira_settings
from test.document_doubles import InMemoryDocumentCatalog
from test.doubles import InMemoryVectorStore


def test_disconnect_one_workspace_does_not_clear_another(tmp_path: Path) -> None:
    settings = jira_settings(load_settings(), tmp_path)
    path = settings.document_catalog.sql_path
    assert path is not None
    underlying = SqlJiraOAuthGrantStore(path)
    ws_a = WorkspaceBoundJiraGrantStore(underlying, "ws_a")
    ws_b = WorkspaceBoundJiraGrantStore(underlying, "ws_b")
    ws_a.save(connection(account_name="alice", connector_id="conn_a"))
    ws_b.save(connection(account_name="bob", connector_id="conn_b"))

    disconnect_jira_oauth(
        settings,
        workspace_id="ws_a",
        connection_store=ws_a,
        catalog=InMemoryDocumentCatalog(),
        vector_store=InMemoryVectorStore(),
    )

    assert ws_a.load() is None
    assert ws_b.load() is not None
    assert ws_b.load().account_name == "bob"
