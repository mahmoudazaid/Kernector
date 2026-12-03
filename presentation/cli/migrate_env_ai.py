"""Offline env → deployment Provider registry migration (#466).

Run with::

    uv run python -m presentation.cli.migrate_env_ai

Compose oneshot ``presentation.cli.migrate`` invokes this after successful
``migrate_deployment_ai`` (#520) and before Chroma.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from application.errors import ConfigurationError
from application.providers.migrate_env_ai import (
    MigrateEnvAiError,
    MigrateEnvAiResult,
)
from composition import load_runtime_settings
from composition.providers.env_ai_migration import migrate_env_ai_from_settings
from domain.providers.errors import ProfileValidationError


def main(
    argv: Sequence[str] | None = None,
    *,
    load_settings: Callable[[], object] = load_runtime_settings,
    migrate: Callable[..., MigrateEnvAiResult] = migrate_env_ai_from_settings,
) -> int:
    """Migrate representable env AI settings into deployment SQL."""
    parser = argparse.ArgumentParser(
        prog="python -m presentation.cli.migrate_env_ai",
        description=(
            "Gap-fill env AI settings into the deployment Provider registry (#466)."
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
    except MigrateEnvAiError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        return 2
    except ProfileValidationError as error:
        # Defense in depth for Compose oneshot: invalid env shape (e.g. non-
        # loopback HTTP Ollama URL) must soft-skip exit 0, never crash migrate.
        print(f"skipped: {error}")
        return 0

    if result.skipped:
        print(result.skip_reason or "skipped: env not fully representable")
        return 0

    print(
        "migrate ok: "
        f"openrouter_credential_inserted={result.openrouter_credential_inserted} "
        f"openrouter_connection_created={result.openrouter_connection_created} "
        f"ollama_connection_created={result.ollama_connection_created} "
        f"models_ensured={result.models_ensured} "
        f"defaults_written={result.defaults_written}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
