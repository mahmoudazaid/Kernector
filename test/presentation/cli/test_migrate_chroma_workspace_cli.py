"""CLI recovery messaging for Chroma workspace migrate (#448/#574)."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

from composition.sqlite_migrate.chroma_workspace import (
    MERGE_ACTION_COPY_MISSING,
    MERGE_ACTION_DEGRADE_MISSING_LEGACY,
    ChromaMergeDiagnostic,
    ChromaMigrateError,
    ChromaMigrateResult,
    SourceMergeReport,
)
from presentation.cli.migrate_chroma_workspace import main


def _sample_diagnostic() -> ChromaMergeDiagnostic:
    return ChromaMergeDiagnostic(
        owner_workspace_id="local",
        sources=(
            SourceMergeReport(
                source_id="doc-a",
                source_type="knowledge_document",
                catalog_status="ready",
                catalog_chunk_count=1,
                workspace_vector_count=0,
                workspace_chunk_ids=(),
                legacy_vector_count=1,
                legacy_chunk_ids=("id-a",),
                action=MERGE_ACTION_COPY_MISSING,
                reason="copy 1 missing",
            ),
            SourceMergeReport(
                source_id="doc-b",
                source_type="knowledge_document",
                catalog_status="ready",
                catalog_chunk_count=1,
                workspace_vector_count=0,
                workspace_chunk_ids=(),
                legacy_vector_count=0,
                legacy_chunk_ids=(),
                action=MERGE_ACTION_DEGRADE_MISSING_LEGACY,
                reason="missing legacy",
            ),
        ),
    )


def test_cli_dry_run_prints_diagnostic_without_migrate() -> None:
    calls: list[str] = []

    def diagnose(_settings, *, claimed_owner: str) -> ChromaMergeDiagnostic:
        calls.append(f"diagnose:{claimed_owner}")
        return _sample_diagnostic()

    def migrate(_settings, *, claimed_owner: str) -> ChromaMigrateResult:
        calls.append(f"migrate:{claimed_owner}")
        raise AssertionError("migrate must not run on --dry-run")

    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        code = main(
            ["--owner", "local", "--dry-run"],
            load_settings=lambda: object(),
            migrate=migrate,
            diagnose=diagnose,
        )

    text = stdout.getvalue()
    assert code == 0
    assert calls == ["diagnose:local"]
    assert "chroma_workspace_dry_run owner=local" in text
    assert "source_id=doc-a" in text
    assert "action=copy_missing" in text
    assert "source_id=doc-b" in text
    assert "action=degrade_missing_legacy" in text
    assert "DEGRADED sources need re-sync/reindex" in text


def test_cli_execute_prints_diagnostic_after_merge() -> None:
    def migrate(_settings, *, claimed_owner: str) -> ChromaMigrateResult:
        return ChromaMigrateResult(
            owner_workspace_id=claimed_owner,
            published_path=Path("/tmp/chroma/local"),
            chunk_count=1,
            diagnostic=_sample_diagnostic(),
        )

    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        code = main(
            ["--owner", "local"],
            load_settings=lambda: object(),
            migrate=migrate,
        )

    text = stdout.getvalue()
    assert code == 0
    assert "chroma_workspace_published" in text
    assert "source_id=doc-a" in text
    assert "action=copy_missing" in text
    assert "degraded_source_ids=doc-b" in text


def test_cli_exits_zero_on_noop_when_no_legacy() -> None:
    def noop(_settings, *, claimed_owner: str):
        return ChromaMigrateResult(
            owner_workspace_id=claimed_owner,
            published_path=Path("/tmp/chroma/local"),
            chunk_count=0,
            skipped_no_legacy=True,
        )

    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        code = main(
            ["--owner", "local"],
            load_settings=lambda: object(),
            migrate=noop,
        )
    assert code == 0
    assert "chroma_workspace_noop" in stdout.getvalue()


def test_cli_prints_rebuild_hint_only_for_ownership_failures() -> None:
    def boom(_settings, *, claimed_owner: str):
        del claimed_owner
        raise ChromaMigrateError(
            "ownership cannot be verified: --owner must equal "
            "DOCUMENT_CATALOG_WORKSPACE_ID"
        )

    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        code = main(
            ["--owner", "other"],
            load_settings=lambda: object(),
            migrate=boom,
        )

    text = stderr.getvalue()
    assert code == 2
    assert "Ownership unverified" in text
    assert "merged automatically" not in text


def test_cli_prints_merge_hint_when_marker_refused_for_unresolved_legacy() -> None:
    def boom(_settings, *, claimed_owner: str):
        del claimed_owner
        raise ChromaMigrateError(
            "merge completed but layout marker was refused: catalog empty while "
            "legacy vectors remain, or sources were left unclassified"
        )

    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        code = main(
            ["--owner", "local"],
            load_settings=lambda: object(),
            migrate=boom,
        )

    text = stderr.getvalue()
    assert code == 2
    assert "merged automatically" in text
    assert "--dry-run" in text
