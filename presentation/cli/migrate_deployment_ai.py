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
from pathlib import Path

from application.errors import ConfigurationError
from application.providers.promote_deployment_ai import (
    PromoteDeploymentAi,
    PromoteDeploymentAiError,
    PromoteDeploymentAiResult,
    PromotionSettingsDefaults,
)
from composition import load_runtime_settings
from composition.providers.deployment_ai_readiness import ambiguous_legacy_workspaces
from infrastructure.config import Settings
from infrastructure.providers.promote_deployment_ai_repo import (
    SqlDeploymentAiPromotionRepository,
)
from infrastructure.providers.secret_crypto import (
    SecretCryptoError,
    secret_crypto_from_vault_settings,
)


def _defaults_from_settings(settings: Settings) -> PromotionSettingsDefaults:
    ollama_timeout = float(settings.ollama.timeout)
    return PromotionSettingsDefaults(
        provider_timeout_by_provider={
            "openrouter": float(settings.openrouter.timeout),
            "ollama": ollama_timeout,
            "openai": float(settings.openai.timeout),
            "anthropic": float(settings.anthropic.timeout),
            "gemini": float(settings.gemini.timeout),
        },
        ollama_base_url=settings.ollama.base_url,
        ollama_default_model=settings.ollama.model,
        ollama_timeout=ollama_timeout,
        # No dedicated probe setting yet — reuse ollama timeout (documented).
        ollama_probe_timeout=ollama_timeout,
    )


def _catalog_path(settings: Settings) -> Path:
    path = settings.document_catalog.sql_path
    if path is None:
        raise ConfigurationError("DOCUMENT_CATALOG_SQL_PATH is required")
    return path


def promote_from_settings(
    settings: Settings,
    *,
    from_workspace: str | None,
) -> PromoteDeploymentAiResult:
    """Run promotion using settings-derived crypto, path, and defaults."""
    crypto = secret_crypto_from_vault_settings(
        settings.credential_vault.master_key,
        settings.credential_vault.key_version,
    )
    repository = SqlDeploymentAiPromotionRepository(
        _catalog_path(settings), crypto=crypto
    )
    return PromoteDeploymentAi(repository=repository).execute(
        from_workspace=from_workspace,
        defaults=_defaults_from_settings(settings),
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
        assert isinstance(settings, Settings)
        result = promote(settings, from_workspace=args.from_workspace)
    except ConfigurationError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        return 2
    except SecretCryptoError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        return 2
    except PromoteDeploymentAiError as error:
        print(f"migrate failed: {error}", file=sys.stderr)
        message = str(error)
        if "multiple workspace AI configurations" in message.casefold():
            try:
                settings = load_settings()
                assert isinstance(settings, Settings)
                workspaces = ambiguous_legacy_workspaces(_catalog_path(settings))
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
