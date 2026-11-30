"""Revoke System Admin (#456).

Run with::

    uv run python -m presentation.cli.revoke_system_admin --username alice

Fails if the target is the final enabled System Admin.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from application.errors import ConfigurationError
from composition.auth.system_admin import revoke_system_admin_for_username


def main(
    argv: Sequence[str] | None = None,
    *,
    revoke: Callable[..., None] = revoke_system_admin_for_username,
) -> int:
    """Revoke System Admin for a username."""
    parser = argparse.ArgumentParser(
        prog="python -m presentation.cli.revoke_system_admin",
        description="Revoke System Admin (blocked for the final enabled admin).",
    )
    parser.add_argument("--username", required=True, help="Target local username")
    try:
        args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as error:
        if error.code in (0, None):
            return 0
        return 2

    try:
        revoke(args.username)
    except ConfigurationError as error:
        print(str(error), file=sys.stderr)
        return 2

    print(f"system_admin revoked username={args.username}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
