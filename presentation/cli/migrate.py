"""Compose oneshot: SQLite schemas then Chroma workspace layout (#486/#448).

Run with::

    uv run python -m presentation.cli.migrate

Runs ``migrate_sqlite`` then ``migrate_chroma_workspace --owner`` from
``DOCUMENT_CATALOG_WORKSPACE_ID``. Chroma "no legacy root" and "already
published" are exit 0 so fresh installs and re-runs stay idempotent.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Sequence

from presentation.cli.migrate_chroma_workspace import main as chroma_main
from presentation.cli.migrate_sqlite import main as sqlite_main


def main(
    argv: Sequence[str] | None = None,
    *,
    run_sqlite: Callable[..., int] = sqlite_main,
    run_chroma: Callable[..., int] = chroma_main,
    getenv: Callable[[str], str | None] = os.getenv,
) -> int:
    """Apply SQLite migrations, then migrate legacy Chroma when present."""
    parser = argparse.ArgumentParser(
        prog="python -m presentation.cli.migrate",
        description=(
            "Idempotent Compose oneshot: SQLite migrations then Chroma "
            "workspace layout (#486/#448)."
        ),
    )
    try:
        parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as error:
        if error.code in (0, None):
            return 0
        return 2

    sqlite_code = run_sqlite([])
    if sqlite_code != 0:
        return sqlite_code

    owner = getenv("DOCUMENT_CATALOG_WORKSPACE_ID")
    if owner is None or not str(owner).strip():
        print(
            "migrate failed: DOCUMENT_CATALOG_WORKSPACE_ID is required "
            "for Chroma workspace migrate",
            file=sys.stderr,
        )
        return 2
    return run_chroma(["--owner", str(owner).strip()])


if __name__ == "__main__":
    raise SystemExit(main())
