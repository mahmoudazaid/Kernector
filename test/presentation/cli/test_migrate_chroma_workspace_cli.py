"""CLI recovery messaging for Chroma workspace migrate (#448)."""

from __future__ import annotations

import io
from contextlib import redirect_stderr

from composition.sqlite_migrate.chroma_workspace import ChromaMigrateError
from presentation.cli.migrate_chroma_workspace import main


def test_cli_prints_conflict_hint_for_preopened_workspace_store() -> None:
    def boom(_settings, *, claimed_owner: str):
        del claimed_owner
        raise ChromaMigrateError(
            "workspace store already exists but is empty while legacy "
            "unscoped data is still present; refusing to publish marker"
        )

    stderr = io.StringIO()
    with redirect_stderr(stderr):
        code = main(
            ["--owner", "local"],
            load_settings=lambda: object(),
            migrate=boom,
        )

    text = stderr.getvalue()
    assert code == 2
    assert "workspace store already exists" in text
    assert "Remove that empty workspace directory" in text
    assert "already holds post-upgrade chunks" not in text
    assert "Ownership unverified" not in text


def test_cli_prints_nonempty_conflict_hint_without_delete_guidance() -> None:
    def boom(_settings, *, claimed_owner: str):
        del claimed_owner
        raise ChromaMigrateError(
            "workspace store already exists while legacy unscoped data is still "
            "present; refusing to publish marker"
        )

    stderr = io.StringIO()
    with redirect_stderr(stderr):
        code = main(
            ["--owner", "local"],
            load_settings=lambda: object(),
            migrate=boom,
        )

    text = stderr.getvalue()
    assert code == 2
    assert "already holds post-upgrade chunks" in text
    assert "Do not delete that directory" in text
    assert "Remove that empty workspace directory" not in text
    assert "Ownership unverified" not in text


def test_cli_prints_rebuild_hint_only_for_ownership_failures() -> None:
    def boom(_settings, *, claimed_owner: str):
        del claimed_owner
        raise ChromaMigrateError(
            "ownership cannot be verified: --owner must equal "
            "DOCUMENT_CATALOG_WORKSPACE_ID"
        )

    stderr = io.StringIO()
    with redirect_stderr(stderr):
        code = main(
            ["--owner", "other"],
            load_settings=lambda: object(),
            migrate=boom,
        )

    text = stderr.getvalue()
    assert code == 2
    assert "Ownership unverified" in text
    assert "Remove that empty workspace directory" not in text
    assert "already holds post-upgrade chunks" not in text
