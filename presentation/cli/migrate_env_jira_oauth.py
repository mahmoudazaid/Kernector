"""Offline env → deployment Jira OAuth app migration (#570).

Run with::

    uv run python -m presentation.cli.migrate_env_jira_oauth

Configure Settings → Jira or run this CLI before enabling the DB-only OAuth
app cutover. Leftover env loader cleanup is owned by #572.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from application.errors import ConfigurationError
from application.jira.migrate_env_jira_oauth import (
    MigrateEnvJiraOAuthError,
    MigrateEnvJiraOAuthResult,
)
from composition import load_runtime_settings
from composition.jira.env_oauth_migration import migrate_env_jira_oauth_from_settings


def main(
    argv: Sequence[str] | None = None,
    *,
    load_settings: Callable[[], object] = load_runtime_settings,
    migrate: Callable[..., MigrateEnvJiraOAuthResult] = migrate_env_jira_oauth_from_settings,
) -> int:
    """Migrate representable env Jira OAuth app settings into deployment SQL."""
    parser = argparse.ArgumentParser(
        prog="python -m presentation.cli.migrate_env_jira_oauth",
        description=(
            "Gap-fill env Jira OAuth application settings into the deployment store (#570)."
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
        result = migrate(settings)
    except ConfigurationError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        return 2
    except MigrateEnvJiraOAuthError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        return 2

    if result.skipped:
        print(result.skip_reason or "skipped")
        return 0

    print(
        "migrate ok: "
        f"cloud_inserted={result.cloud_inserted} "
        f"data_center_inserted={result.data_center_inserted} "
        f"cloud_skip={result.cloud_skip_reason!r} "
        f"data_center_skip={result.data_center_skip_reason!r}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
