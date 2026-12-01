"""Composition binds vector/catalog stores to trusted workspace_id (#448)."""

from __future__ import annotations

from pathlib import Path

import pytest

from composition.container import (
    build_chroma_vector_store,
    build_document_catalog,
    build_vector_store,
    load_settings,
)
from domain.knowledge import (
    DocumentChunk,
    EmbeddedChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from infrastructure.vectorstore.dual_write import DualWriteVectorStore
from infrastructure.vectorstore.workspace_path import workspace_chroma_persist_path


@pytest.fixture
def chroma_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "chroma"
    monkeypatch.setenv("CHROMA_PERSIST_PATH", str(root))
    monkeypatch.setenv("CHROMA_COLLECTION", "kernector_knowledge")
    monkeypatch.setenv("HYBRID_SEARCH_ENABLED", "true")
    monkeypatch.setenv("HYBRID_ALPHA", "0.5")
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "env_ws")
    monkeypatch.setenv(
        "DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite")
    )
    return root


def test_build_vector_store_uses_case_safe_workspace_subdir(
    chroma_root: Path,
) -> None:
    settings = load_settings()
    store = build_vector_store(settings, workspace_id="ws_a")
    expected = workspace_chroma_persist_path(chroma_root, "ws_a")
    assert isinstance(store, DualWriteVectorStore)
    chroma = build_chroma_vector_store(settings, workspace_id="ws_a")
    assert chroma._config.persist_path == expected


def test_build_vector_store_defaults_to_env_workspace(chroma_root: Path) -> None:
    settings = load_settings()
    chroma = build_chroma_vector_store(settings)
    assert chroma._config.persist_path == workspace_chroma_persist_path(
        chroma_root, "env_ws"
    )


def test_different_workspaces_get_isolated_stores(chroma_root: Path) -> None:
    settings = load_settings()
    a = build_vector_store(settings, workspace_id="ws_a")
    b = build_vector_store(settings, workspace_id="ws_b")
    chunk = EmbeddedChunk(
        chunk=DocumentChunk(
            metadata=SourceMetadata(
                SourceReference("doc", SourceType.KNOWLEDGE_DOCUMENT)
            ),
            index=0,
            content="only-in-a",
        ),
        vector=[1.0, 0.0, 0.0],
    )
    a.upsert([chunk])
    assert len(a.search([1.0, 0.0, 0.0], 5)) == 1
    assert b.search([1.0, 0.0, 0.0], 5) == ()


def test_build_document_catalog_accepts_workspace_id(
    chroma_root: Path, tmp_path: Path
) -> None:
    settings = load_settings()
    catalog_a = build_document_catalog(settings, workspace_id="ws_a")
    catalog_b = build_document_catalog(settings, workspace_id="ws_b")
    assert catalog_a is not catalog_b
    # Bound adapters only see their workspace (empty initially).
    assert catalog_a.all() == ()
    assert catalog_b.all() == ()
