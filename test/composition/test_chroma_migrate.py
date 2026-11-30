"""Offline Chroma workspace migration (#448)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from composition.container import load_settings
from composition.sqlite_migrate.chroma_workspace import (
    LAYOUT_MARKER,
    STAGING_DIRNAME,
    ChromaMigrateError,
    is_legacy_unscoped_root,
    migrate_chroma_workspace,
    verify_historical_ownership,
)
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

REPO_ROOT = Path(__file__).resolve().parents[2]


def _seed_legacy(root: Path, collection: str = "kernector_knowledge") -> int:
    store = ChromaVectorStore(ChromaSettings(persist_path=root, collection=collection))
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
    monkeypatch.setenv("DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite"))
    return root


def test_verify_ownership_requires_matching_env(migrate_env: Path) -> None:
    settings = load_settings()
    assert verify_historical_ownership(settings=settings, claimed_owner="local") == ("local")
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
    assert "mtime_ns=" not in marker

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


def test_already_published_survives_cross_process_oneshot(
    migrate_env: Path,
) -> None:
    """Fingerprint must not self-invalidate when each oneshot is a new process."""
    root = migrate_env
    _seed_legacy(root)
    child_env = {
        **os.environ,
        "CHROMA_PERSIST_PATH": str(root),
        "CHROMA_COLLECTION": "kernector_knowledge",
        "DOCUMENT_CATALOG_WORKSPACE_ID": "local",
        "DOCUMENT_CATALOG_SQL_PATH": str(root.parent / "catalog.sqlite"),
    }
    script = (
        "from composition.container import load_settings\n"
        "from composition.sqlite_migrate.chroma_workspace import "
        "migrate_chroma_workspace\n"
        "result = migrate_chroma_workspace(load_settings(), claimed_owner='local')\n"
        "print(result.already_published, result.chunk_count)\n"
    )
    first = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=child_env,
    )
    assert first.returncode == 0, first.stderr
    assert first.stdout.strip().startswith("False ")
    second = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=child_env,
    )
    assert second.returncode == 0, second.stderr
    assert second.stdout.strip().startswith("True ")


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
    assert (
        len(
            ChromaVectorStore(
                ChromaSettings(
                    persist_path=target,
                    collection="kernector_knowledge",
                )
            ).list_embedded_chunks()
        )
        == 0
    )

    with pytest.raises(ChromaMigrateError, match="workspace store already exists"):
        migrate_chroma_workspace(settings, claimed_owner="local")
    assert not (root / LAYOUT_MARKER).exists()
    assert is_legacy_unscoped_root(root)
    assert (
        len(
            ChromaVectorStore(
                ChromaSettings(persist_path=root, collection="kernector_knowledge")
            ).list_embedded_chunks()
        )
        == seeded
    )
