"""Bootstrap or grant System Admin (#456).

Run with::

    uv run python -m presentation.cli.grant_system_admin --username alice

When an enabled System Admin already exists, pass ``--actor`` naming that admin
to grant another. Recovery with zero enabled admins omits ``--actor``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from application.errors import ConfigurationError
from composition.auth.system_admin import bootstrap_or_grant_system_admin
from domain.auth.models import SystemRole


def main(
    argv: Sequence[str] | None = None,
    *,
    grant: Callable[..., SystemRole] = bootstrap_or_grant_system_admin,
) -> int:
    """Grant System Admin and print the target user id."""
    parser = argparse.ArgumentParser(
        prog="python -m presentation.cli.grant_system_admin",
        description=(
            "Bootstrap the first System Admin, or grant another via --actor."
        ),
    )
    parser.add_argument("--username", required=True, help="Target local username")
    parser.add_argument(
        "--actor",
        default=None,
        help="Enabled System Admin username required after bootstrap",
    )
    try:
        args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as error:
        if error.code in (0, None):
            return 0
        return 2

    try:
        role = grant(args.username, actor_username=args.actor)
    except ConfigurationError as error:
        print(str(error), file=sys.stderr)
        return 2

    print(f"system_admin granted user_id={role.user_id} username={args.username}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
