"""Offline Chroma workspace migration (#448)."""

from __future__ import annotations

import os
import subprocess
import sys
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

REPO_ROOT = Path(__file__).resolve().parents[2]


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
    """Chroma migrate fixture without System AI (layout publish must not deadlock)."""
    root = tmp_path / "chroma"
    monkeypatch.setenv("CHROMA_PERSIST_PATH", str(root))
    monkeypatch.setenv("CHROMA_COLLECTION", "kernector_knowledge")
    monkeypatch.setenv("DOCUMENT_CATALOG_WORKSPACE_ID", "local")
    monkeypatch.setenv(
        "DOCUMENT_CATALOG_SQL_PATH", str(tmp_path / "catalog.sqlite")
    )
    return root


@pytest.fixture
def migrate_env_system_ai(
    migrate_env: Path, seed_system_ai: Path
) -> Path:
    """Migrate env plus System AI Defaults for profile/fingerprint proof paths."""
    assert seed_system_ai.exists()
    return migrate_env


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


def test_stage_publish_without_system_ai_still_seals_marker(
    migrate_env: Path,
) -> None:
    """Legacy-only stage→publish must not require System AI (#574 Compose)."""
    from presentation.cli.migrate_chroma_workspace import main as chroma_main

    root = migrate_env
    seeded = _seed_legacy(root)
    settings = load_settings()

    first = migrate_chroma_workspace(settings, claimed_owner="local")
    assert first.chunk_count == seeded
    assert first.already_published is False
    assert (root / LAYOUT_MARKER).exists()

    # CLI path must exit 0 even when System AI defaults are absent.
    assert chroma_main(["--owner", "local"]) == 0
    again = migrate_chroma_workspace(settings, claimed_owner="local")
    assert again.already_published is True


def test_stage_publish_degrades_when_system_ai_missing_for_ready_rows(
    migrate_env: Path,
) -> None:
    """READY proof without System AI degrades rows but still seals layout (#574)."""
    from datetime import UTC, datetime

    from composition.container import build_document_catalog
    from domain.knowledge import CatalogDocument, CatalogStatus

    root = migrate_env
    _seed_legacy(root)
    settings = load_settings()
    now = datetime(2024, 1, 1, tzinfo=UTC)
    catalog = build_document_catalog(settings, workspace_id="local")
    catalog.upsert(
        CatalogDocument(
            reference=SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT),
            file_name="doc-1.md",
            title="doc-1",
            content_format="text/markdown",
            status=CatalogStatus.READY,
            created_at=now,
            updated_at=now,
            chunk_count=1,
            error=None,
            processing_fingerprint="legacy-fp",
        )
    )

    result = migrate_chroma_workspace(settings, claimed_owner="local")

    assert result.already_published is False
    assert (root / LAYOUT_MARKER).exists()
    assert result.diagnostic is not None
    assert result.diagnostic.sources[0].action == "degrade_incompatible_profile"
    assert "System AI" in result.diagnostic.sources[0].reason
    refreshed = catalog.get(
        SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT)
    )
    assert refreshed is not None
    assert refreshed.status == CatalogStatus.DEGRADED


def test_stage_publish_degrades_incomplete_catalog_sources(
    migrate_env_system_ai: Path,
) -> None:
    """After full-tree stage→publish, incomplete READY rows become DEGRADED (#574)."""
    from datetime import UTC, datetime

    from composition.container import (
        build_document_catalog,
        build_processing_profile,
    )
    from application.providers.embedding_identity import (
        equivalent_processing_fingerprints,
    )
    from domain.knowledge import CatalogDocument, CatalogStatus

    root = migrate_env_system_ai
    _seed_legacy(root)
    settings = load_settings()
    fingerprints = equivalent_processing_fingerprints(
        build_processing_profile(settings, workspace_id="local")
    )
    matching_fp = next(iter(fingerprints))
    now = datetime(2024, 1, 1, tzinfo=UTC)
    catalog = build_document_catalog(settings, workspace_id="local")
    catalog.upsert(
        CatalogDocument(
            reference=SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT),
            file_name="doc-1.md",
            title="doc-1",
            content_format="text/markdown",
            status=CatalogStatus.READY,
            created_at=now,
            updated_at=now,
            chunk_count=3,
            error=None,
            processing_fingerprint=matching_fp,
        )
    )

    result = migrate_chroma_workspace(settings, claimed_owner="local")

    assert result.already_published is False
    assert (root / LAYOUT_MARKER).exists()
    assert result.diagnostic is not None
    assert result.diagnostic.sources[0].action == "degrade_missing_legacy"
    refreshed = catalog.get(
        SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT)
    )
    assert refreshed is not None
    assert refreshed.status == CatalogStatus.DEGRADED


def test_stage_publish_degrades_null_processing_fingerprint(
    migrate_env_system_ai: Path,
) -> None:
    """True-legacy READY rows with NULL fingerprint become DEGRADED (#574)."""
    from datetime import UTC, datetime

    from composition.container import build_document_catalog
    from domain.knowledge import CatalogDocument, CatalogStatus

    root = migrate_env_system_ai
    _seed_legacy(root)
    settings = load_settings()
    now = datetime(2024, 1, 1, tzinfo=UTC)
    catalog = build_document_catalog(settings, workspace_id="local")
    catalog.upsert(
        CatalogDocument(
            reference=SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT),
            file_name="doc-1.md",
            title="doc-1",
            content_format="text/markdown",
            status=CatalogStatus.READY,
            created_at=now,
            updated_at=now,
            chunk_count=1,
            error=None,
            processing_fingerprint=None,
        )
    )

    result = migrate_chroma_workspace(settings, claimed_owner="local")

    assert result.already_published is False
    assert (root / LAYOUT_MARKER).exists()
    assert result.diagnostic is not None
    assert result.diagnostic.sources[0].action == "degrade_incompatible_profile"
    assert "System AI" not in result.diagnostic.sources[0].reason
    refreshed = catalog.get(
        SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT)
    )
    assert refreshed is not None
    assert refreshed.status == CatalogStatus.DEGRADED


def test_merges_legacy_into_empty_preopened_workspace(
    migrate_env_system_ai: Path,
) -> None:
    """Empty workspace beside legacy is recovered by whole-source merge (#574)."""
    from datetime import UTC, datetime

    from composition.container import (
        build_chroma_vector_store,
        build_document_catalog,
        build_processing_profile,
    )
    from domain.knowledge import (
        CatalogDocument,
        CatalogStatus,
        fingerprint_embedding_model,
    )

    root = migrate_env_system_ai
    settings = load_settings()
    profile = fingerprint_embedding_model(
        build_processing_profile(settings, workspace_id="local").embedding_model
    )
    legacy = ChromaVectorStore(
        ChromaSettings(persist_path=root, collection="kernector_knowledge")
    )
    legacy.upsert(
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
                embedding_profile=profile,
            )
        ]
    )
    seeded = legacy.count()
    now = datetime(2024, 1, 1, tzinfo=UTC)
    catalog = build_document_catalog(settings, workspace_id="local")
    catalog.upsert(
        CatalogDocument(
            reference=SourceReference("doc-1", SourceType.KNOWLEDGE_DOCUMENT),
            file_name="doc-1.md",
            title="doc-1",
            content_format="text/markdown",
            status=CatalogStatus.READY,
            created_at=now,
            updated_at=now,
            chunk_count=1,
            error=None,
        )
    )
    # First serve path: opens PersistentClient under <root>/<hex(owner)>.
    build_chroma_vector_store(settings)
    target = workspace_chroma_persist_path(root, "local")
    assert target.exists() and any(target.iterdir())
    assert is_legacy_unscoped_root(root)

    result = migrate_chroma_workspace(settings, claimed_owner="local")

    assert result.chunk_count == seeded
    assert result.diagnostic is not None
    assert result.diagnostic.sources[0].action == "copy_missing"
    assert (root / LAYOUT_MARKER).exists()
    assert is_legacy_unscoped_root(root) is False
    published = ChromaVectorStore(
        ChromaSettings(
            persist_path=result.published_path,
            collection="kernector_knowledge",
        )
    )
    assert published.count() == seeded
