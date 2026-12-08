"""Offline ownership-verified Chroma workspace layout migration (#448/#574).

Run with::

    uv run python -m presentation.cli.migrate_chroma_workspace --owner <workspace_id>
    uv run python -m presentation.cli.migrate_chroma_workspace --owner <workspace_id> --dry-run

``--owner`` must equal ``DOCUMENT_CATALOG_WORKSPACE_ID``. With ``--dry-run``,
prints a per-source merge diagnostic without writing vectors, catalog rows, or
the layout marker. Execute merges proven legacy chunks into the workspace store
and prints the same diagnostic shape afterward. ``DEGRADED`` sources need
re-sync/reindex; exit non-zero only for hard failures (ownership / I/O).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from application.errors import ConfigurationError
from composition import load_runtime_settings
from composition.sqlite_migrate.chroma_workspace import (
    ChromaMergeDiagnostic,
    ChromaMigrateError,
    ChromaMigrateResult,
    diagnose_chroma_workspace_merge,
    format_merge_diagnostic,
    is_ownership_migrate_error,
    legacy_root_changed_hint,
    migrate_chroma_workspace,
    workspace_scoped_rebuild_hint,
    workspace_store_conflict_hint,
    workspace_store_nonempty_conflict_hint,
)


def main(
    argv: Sequence[str] | None = None,
    *,
    load_settings: Callable[[], object] = load_runtime_settings,
    migrate: Callable[..., ChromaMigrateResult] = migrate_chroma_workspace,
    diagnose: Callable[..., ChromaMergeDiagnostic] = diagnose_chroma_workspace_merge,
) -> int:
    """Migrate legacy Chroma root into the owning workspace directory."""
    parser = argparse.ArgumentParser(
        prog="python -m presentation.cli.migrate_chroma_workspace",
        description=(
            "Plan or execute legacy Chroma merge into a workspace-scoped "
            "persist directory (#448/#574). Dry-run prints per-source actions "
            "(copy_missing / already_healthy / degrade_*); execute applies "
            "proven copies. DEGRADED sources need re-sync/reindex."
        ),
    )
    parser.add_argument(
        "--owner",
        required=True,
        help="Historical owner workspace id (must equal DOCUMENT_CATALOG_WORKSPACE_ID)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Print merge diagnostic only (no vector/catalog/marker writes). "
            "Stable fields: source_id, action, reason, degraded_source_ids."
        ),
    )
    try:
        args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as error:
        if error.code in (0, None):
            return 0
        return 2

    try:
        settings = load_settings()
        if args.dry_run:
            diagnostic = diagnose(settings, claimed_owner=args.owner)
            print(
                f"chroma_workspace_dry_run owner={diagnostic.owner_workspace_id}"
            )
            print(format_merge_diagnostic(diagnostic))
            return 0
        result = migrate(settings, claimed_owner=args.owner)
    except ConfigurationError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        return 2
    except ChromaMigrateError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        message = str(error)
        if is_ownership_migrate_error(message):
            print(workspace_scoped_rebuild_hint(args.owner), file=sys.stderr)
        elif "legacy chroma root changed" in message.casefold() or (
            "legacy_fingerprint" in message.casefold()
        ):
            print(legacy_root_changed_hint(args.owner), file=sys.stderr)
        elif "layout marker was refused" in message.casefold() or (
            "catalog empty while" in message.casefold()
        ):
            print(workspace_store_conflict_hint(args.owner), file=sys.stderr)
        elif "already exists but is empty" in message.casefold():
            print(workspace_store_conflict_hint(args.owner), file=sys.stderr)
        elif "workspace store already exists" in message.casefold():
            print(
                workspace_store_nonempty_conflict_hint(args.owner),
                file=sys.stderr,
            )
        return 2

    if result.skipped_no_legacy:
        state = "noop"
    elif result.already_published:
        state = "already_published"
    else:
        state = "published"
    print(
        f"chroma_workspace_{state} owner={result.owner_workspace_id} "
        f"path={result.published_path} chunks={result.chunk_count}"
    )
    if result.diagnostic is not None:
        print(format_merge_diagnostic(result.diagnostic))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
