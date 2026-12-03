"""CLI redaction and exit codes for migrate_env_ai (#466)."""

from __future__ import annotations

import io
from contextlib import redirect_stderr, redirect_stdout

import pytest

from application.providers.migrate_env_ai import (
    MigrateEnvAiError,
    MigrateEnvAiResult,
)
from domain.providers.errors import ProfileValidationError
from presentation.cli.migrate_env_ai import main

_SECRET = "sk-openrouter-never-print-this-secret"


def test_success_stdout_never_contains_api_key() -> None:
    def migrate(_settings):
        return MigrateEnvAiResult(
            skipped=False,
            openrouter_credential_inserted=True,
            openrouter_connection_created=True,
            ollama_connection_created=True,
            models_ensured=3,
            defaults_written=True,
        )

    stdout = io.StringIO()
    stderr = io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = main(
            [],
            load_settings=lambda: object(),
            migrate=migrate,
        )
    assert code == 0
    out = stdout.getvalue() + stderr.getvalue()
    assert _SECRET not in out
    assert "api_key" not in out.casefold()
    assert "migrate ok:" in out
    assert "models_ensured=3" in out


def test_skipped_message_is_non_secret() -> None:
    def migrate(_settings):
        return MigrateEnvAiResult(
            skipped=True,
            skip_reason="skipped: env not fully representable",
        )

    stdout = io.StringIO()
    with redirect_stdout(stdout):
        code = main([], load_settings=lambda: object(), migrate=migrate)
    assert code == 0
    assert "skipped: env not fully representable" in stdout.getvalue()
    assert _SECRET not in stdout.getvalue()


def test_failure_stderr_never_contains_api_key() -> None:
    def migrate(_settings):
        raise MigrateEnvAiError(
            "credential vault master key is required to migrate OpenRouter API key"
        )

    stderr = io.StringIO()
    with redirect_stderr(stderr):
        code = main([], load_settings=lambda: object(), migrate=migrate)
    assert code == 2
    text = stderr.getvalue()
    assert "migrate failed:" in text
    assert _SECRET not in text
    assert "sk-" not in text


def test_profile_validation_soft_skips_exit_zero() -> None:
    def migrate(_settings):
        raise ProfileValidationError("base_url must use https")

    stdout = io.StringIO()
    with redirect_stdout(stdout):
        code = main([], load_settings=lambda: object(), migrate=migrate)
    assert code == 0
    assert "skipped: base_url must use https" in stdout.getvalue()
    assert _SECRET not in stdout.getvalue()
