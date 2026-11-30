"""Offline Chroma workspace migration (#448)."""

from __future__ import annotations

from pathlib import Path

import pytest

from composition.sqlite_migrate.chroma_workspace import (
    ChromaMigrateError,
    LAYOUT_MARKER,
    STAGING_DIRNAME,
    is_legacy_unscoped_root,
    migrate_chroma_workspace,
    verify_historical_ownership,
)
from composition.container import load_settings
from domain.knowledge import (
    DocumentChunk,
    EmbeddedChunk,
    SourceMetadata,
    SourceReference,
    SourceType,
)
from infrastructure.config import ChromaSettings
from infrastructure.vectorstore.chroma import ChromaVectorStore
from infrastructure.vectorstore.workspace_path import workspace_chroma_persist_path


def _seed_legacy(root: Path, collection: str = "kernector_knowledge") -> int:
    store = ChromaVectorStore(
        ChromaSettings(persist_path=root, collection=collection)
    )
    store.upsert(
        [
            EmbeddedChunk(
                chunk=DocumentChunk(
                    metadata=SourceMetadata(
                        SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT)
                    ),
                    index=0,
                    content="legacy body",
                ),
                vector=[1.0, 0.0, 0.0],
            )
        ]
    )
    return store.count()


@pytest.fixture
def migrate_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "chroma"
    monkeypatch.setenv("CHROMA_PERSIST_PATH", str(root))
    monkeypatch.setenv("CHROMA_COLLECTION", "kernector_knowledge")
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "local")
    monkeypatch.setenv(
        "DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite")
    )
    return root


def test_verify_ownership_requires_matching_env(migrate_env: Path) -> None:
    settings = load_settings()
    assert verify_historical_ownership(settings=settings, claimed_owner="local") == (
        "local"
    )
    with pytest.raises(ChromaMigrateError, match="ownership cannot be verified"):
        verify_historical_ownership(settings=settings, claimed_owner="other")


def test_migrate_stage_verify_publish_preserves_legacy(
    migrate_env: Path,
) -> None:
    root = migrate_env
    seeded = _seed_legacy(root)
    assert is_legacy_unscoped_root(root)
    settings = load_settings()

    result = migrate_chroma_workspace(settings, claimed_owner="local")

    assert result.chunk_count == seeded
    assert result.published_path == workspace_chroma_persist_path(root, "local")
    assert result.published_path.is_dir()
    assert (root / LAYOUT_MARKER).exists()
    # Marker means the root is no longer treated as an unscoped legacy tree.
    assert is_legacy_unscoped_root(root) is False
    # Legacy vendor files remain at root until a separate archive step.
    assert any(root.iterdir())
    published = ChromaVectorStore(
        ChromaSettings(
            persist_path=result.published_path,
            collection="kernector_knowledge",
        )
    )
    assert len(published.list_embedded_chunks()) == seeded


def test_interrupted_staging_is_retryable(migrate_env: Path) -> None:
    root = migrate_env
    _seed_legacy(root)
    settings = load_settings()
    staging = root / STAGING_DIRNAME / "partial"
    staging.mkdir(parents=True)
    (staging / "junk").write_text("interrupted", encoding="utf-8")

    result = migrate_chroma_workspace(settings, claimed_owner="local")

    assert result.published_path.is_dir()
    assert not (root / STAGING_DIRNAME).exists()


def test_noop_when_no_legacy_root(migrate_env: Path) -> None:
    root = migrate_env
    root.mkdir(parents=True)
    settings = load_settings()
    result = migrate_chroma_workspace(settings, claimed_owner="local")
    assert result.skipped_no_legacy is True
    assert result.chunk_count == 0
    assert result.already_published is False
    assert not (root / LAYOUT_MARKER).exists()


def test_refuses_already_published_when_legacy_root_changes(
    migrate_env: Path,
) -> None:
    """Rollback windows that write the unscoped root must not stay silent."""
    root = migrate_env
    _seed_legacy(root)
    settings = load_settings()
    first = migrate_chroma_workspace(settings, claimed_owner="local")
    assert first.already_published is False
    marker = (root / LAYOUT_MARKER).read_text(encoding="utf-8")
    assert "legacy_fingerprint=" in marker

    again = migrate_chroma_workspace(settings, claimed_owner="local")
    assert again.already_published is True

    # Simulate a pre-#448 rollback image writing the unscoped root.
    rolled_back = ChromaVectorStore(
        ChromaSettings(persist_path=root, collection="kernector_knowledge")
    )
    rolled_back.upsert(
        [
            EmbeddedChunk(
                chunk=DocumentChunk(
                    metadata=SourceMetadata(
                        SourceReference("doc-rollback", SourceType.KNOWLEDGE_DOCUMENT)
                    ),
                    index=0,
                    content="written during rollback",
                ),
                vector=[0.0, 1.0, 0.0],
            )
        ]
    )

    with pytest.raises(ChromaMigrateError, match="legacy Chroma root changed"):
        migrate_chroma_workspace(settings, claimed_owner="local")


def test_refuses_to_publish_marker_for_empty_workspace_target(migrate_env: Path) -> None:
    """Opening the workspace store before migrate must not skip legacy data."""
    from composition.container import build_chroma_vector_store

    root = migrate_env
    seeded = _seed_legacy(root)
    settings = load_settings()
    # First serve path: opens PersistentClient under <root>/<hex(owner)>.
    build_chroma_vector_store(settings)
    target = workspace_chroma_persist_path(root, "local")
    assert target.exists() and any(target.iterdir())
    assert is_legacy_unscoped_root(root)
    assert len(
        ChromaVectorStore(
            ChromaSettings(
                persist_path=target,
                collection="kernector_knowledge",
            )
        ).list_embedded_chunks()
    ) == 0

    with pytest.raises(ChromaMigrateError, match="workspace store already exists"):
        migrate_chroma_workspace(settings, claimed_owner="local")
    assert not (root / LAYOUT_MARKER).exists()
    assert is_legacy_unscoped_root(root)
    assert len(
        ChromaVectorStore(
            ChromaSettings(persist_path=root, collection="kernector_knowledge")
        ).list_embedded_chunks()
    ) == seeded
