"""Offline env → Hub per-workspace Jira configuration backfill (#567).

Run with::

    uv run python -m presentation.cli.migrate_jira_workspace_config

Compose oneshot ``presentation.cli.migrate`` invokes this after successful
``migrate_sqlite`` so migration 027 exists before the marker write.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from application.errors import ConfigurationError
from application.jira.backfill_workspace_config import BackfillWorkspaceJiraConfigResult
from composition import load_runtime_settings
from composition.jira.backfill_workspace_config import (
    backfill_workspace_jira_config_from_settings,
)
from domain.errors import DomainValidationError


def main(
    argv: Sequence[str] | None = None,
    *,
    load_settings: Callable[[], object] = load_runtime_settings,
    backfill: Callable[..., BackfillWorkspaceJiraConfigResult] = (
        backfill_workspace_jira_config_from_settings
    ),
) -> int:
    """Seed existing workspaces from legacy Jira env exactly once."""
    parser = argparse.ArgumentParser(
        prog="python -m presentation.cli.migrate_jira_workspace_config",
        description=(
            "One-shot Hub Jira workspace configuration backfill from env (#567)."
        ),
    )
    try:
        parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as error:
        if error.code in (0, None):
            return 0
        return 2

    try:
        settings = load_settings()
        result = backfill(settings)
    except ConfigurationError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        return 2
    except (ValueError, DomainValidationError) as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        return 2
    except RuntimeError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        return 2

    if result.already_completed:
        print("skipped: workspace Jira backfill already completed")
        return 0

    print(
        "migrate ok: "
        f"workspaces_seeded={result.workspaces_seeded} "
        f"workspaces_skipped_existing={result.workspaces_skipped_existing}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
