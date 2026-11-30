"""Offline ownership-verified Chroma workspace layout migration (#448).

Run with::

    uv run python -m presentation.cli.migrate_chroma_workspace --owner <workspace_id>

``--owner`` must equal ``DOCUMENT_CATALOG_WORKSPACE_ID``. Legacy root data is
copied to staging, verified, then published under the case-safe workspace
directory. The legacy root is left intact until publish succeeds.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from application.errors import ConfigurationError
from composition import load_runtime_settings
from composition.sqlite_migrate.chroma_workspace import (
    ChromaMigrateError,
    ChromaMigrateResult,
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
) -> int:
    """Migrate legacy Chroma root into the owning workspace directory."""
    parser = argparse.ArgumentParser(
        prog="python -m presentation.cli.migrate_chroma_workspace",
        description=(
            "Stage, verify, and publish legacy Chroma data into a "
            "workspace-scoped persist directory (#448)."
        ),
    )
    parser.add_argument(
        "--owner",
        required=True,
        help="Historical owner workspace id (must equal DOCUMENT_CATALOG_WORKSPACE_ID)",
    )
    try:
        args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as error:
        if error.code in (0, None):
            return 0
        return 2

    try:
        settings = load_settings()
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
