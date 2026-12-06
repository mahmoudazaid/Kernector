"""Compose oneshot: SQLite, Hub Jira, deployment AI, env AI, then Chroma.

Run with::

    uv run python -m presentation.cli.migrate

Runs ``migrate_sqlite``, then ``migrate_jira_workspace_config`` (#567), then
``migrate_deployment_ai`` (optional ``DEPLOYMENT_AI_FROM_WORKSPACE``), then
``migrate_env_ai`` (#466), then ``migrate_chroma_workspace --owner`` from
``DOCUMENT_CATALOG_WORKSPACE_ID``. If SQLite exits non-zero, later steps are
skipped. If Jira backfill exits non-zero, AI and Chroma are skipped. If
deployment AI exits non-zero, env AI and Chroma are skipped. If env AI exits
non-zero, Chroma is skipped. Chroma "no legacy root" and "already published"
are exit 0 so fresh installs and re-runs stay idempotent.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Sequence

from presentation.cli.migrate_chroma_workspace import main as chroma_main
from presentation.cli.migrate_deployment_ai import main as deployment_ai_main
from presentation.cli.migrate_env_ai import main as env_ai_main
from presentation.cli.migrate_jira_workspace_config import main as jira_workspace_main
from presentation.cli.migrate_sqlite import main as sqlite_main


def main(
    argv: Sequence[str] | None = None,
    *,
    run_sqlite: Callable[..., int] = sqlite_main,
    run_jira_workspace: Callable[..., int] = jira_workspace_main,
    run_deployment_ai: Callable[..., int] = deployment_ai_main,
    run_env_ai: Callable[..., int] = env_ai_main,
    run_chroma: Callable[..., int] = chroma_main,
    getenv: Callable[[str], str | None] = os.getenv,
) -> int:
    """Apply SQLite migrations, Hub Jira backfill, AI migrations, then Chroma."""
    parser = argparse.ArgumentParser(
        prog="python -m presentation.cli.migrate",
        description=(
            "Idempotent Compose oneshot: SQLite migrations, Hub Jira workspace "
            "config backfill (#567), deployment AI promotion (#520), env AI "
            "migration (#466), then Chroma workspace layout (#486/#448)."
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

    jira_code = run_jira_workspace([])
    if jira_code != 0:
        return jira_code

    deployment_argv: list[str] = []
    from_workspace = getenv("DEPLOYMENT_AI_FROM_WORKSPACE")
    if from_workspace is not None and str(from_workspace).strip():
        deployment_argv.extend(
            ["--from-workspace", str(from_workspace).strip()]
        )
    deployment_code = run_deployment_ai(deployment_argv)
    if deployment_code != 0:
        return deployment_code

    env_ai_code = run_env_ai([])
    if env_ai_code != 0:
        return env_ai_code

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
