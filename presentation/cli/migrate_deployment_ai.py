"""Offline promotion of workspace AI storage to deployment scope (#520).

Run with::

    uv run python -m presentation.cli.migrate_deployment_ai [--from-workspace <id>]

Compose oneshot ``presentation.cli.migrate`` invokes this after SQLite DDL and
before Chroma. Multi-workspace ambiguity fails closed with an actionable command.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from application.errors import ConfigurationError
from application.providers.promote_deployment_ai import (
    PromoteDeploymentAiError,
    PromoteDeploymentAiResult,
)
from composition import load_runtime_settings
from composition.providers.deployment_ai_promotion import (
    legacy_workspaces_from_settings,
    promote_from_settings,
)


def main(
    argv: Sequence[str] | None = None,
    *,
    load_settings: Callable[[], object] = load_runtime_settings,
    promote: Callable[..., PromoteDeploymentAiResult] = promote_from_settings,
) -> int:
    """Promote legacy workspace AI rows into deployment storage."""
    parser = argparse.ArgumentParser(
        prog="python -m presentation.cli.migrate_deployment_ai",
        description=(
            "Promote workspace AI credentials/profiles to deployment scope (#520)."
        ),
    )
    parser.add_argument(
        "--from-workspace",
        default=None,
        help=(
            "Source workspace id (accepted for a single workspace; required when "
            "multiple legacy workspace AI configurations exist)"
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
        result = promote(settings, from_workspace=args.from_workspace)
    except ConfigurationError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        return 2
    except PromoteDeploymentAiError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        message = str(error)
        if "multiple workspace AI configurations" in message.casefold():
            try:
                workspaces = legacy_workspaces_from_settings(load_settings())
                if workspaces:
                    print(
                        "workspaces: " + ", ".join(workspaces),
                        file=sys.stderr,
                    )
            except Exception:
                pass
        return 2

    print(
        "migrate ok: "
        f"completed={result.completed} "
        f"already_completed={result.already_completed} "
        f"source_workspace_id={result.source_workspace_id!r} "
        f"credentials_promoted={result.credentials_promoted} "
        f"configuration_written={result.configuration_written}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
