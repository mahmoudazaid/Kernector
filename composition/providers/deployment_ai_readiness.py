"""Deployment AI promotion readiness checks for migrate/composition (#520)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from application.providers.promote_deployment_ai import PromoteDeploymentAiError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.providers._vault import CredentialVaultStoreError

_PROMOTE_COMMAND = (
    "python -m presentation.cli.migrate_deployment_ai"
)


def legacy_workspace_ai_present(path: Path) -> bool:
    """Return whether legacy workspace AI credential/profile rows exist."""
    if not path.exists():
        return False
    apply_migrations(path)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        for table in ("workspace_ai_credentials", "workspace_ai_profiles"):
            try:
                row = connection.execute(
                    f"SELECT 1 FROM {table} LIMIT 1"
                ).fetchone()
            except sqlite3.Error:
                continue
            if row is not None:
                return True
        return False
    finally:
        connection.close()


def promotion_completed(path: Path) -> bool:
    """Return whether deployment AI promotion completed marker is set."""
    if not path.exists():
        return False
    apply_migrations(path)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        try:
            row = connection.execute(
                "SELECT completed FROM deployment_ai_promotion_state WHERE id = 1"
            ).fetchone()
        except sqlite3.Error as error:
            raise CredentialVaultStoreError(
                "could not read deployment AI promotion state"
            ) from error
        return row is not None and int(row["completed"]) == 1
    finally:
        connection.close()


def require_deployment_ai_promotion_ready(path: Path) -> None:
    """Fail closed when legacy AI data exists and promotion is incomplete."""
    if not legacy_workspace_ai_present(path):
        return
    if promotion_completed(path):
        return
    raise PromoteDeploymentAiError(
        "legacy workspace AI configuration exists but deployment promotion "
        f"is incomplete; run `{_PROMOTE_COMMAND}` "
        "(add `--from-workspace <id>` when multiple workspaces have AI data)"
    )


def ambiguous_legacy_workspaces(path: Path) -> tuple[str, ...]:
    """Return sorted workspace ids that have legacy AI rows."""
    if not path.exists():
        return ()
    apply_migrations(path)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        workspaces: set[str] = set()
        for table in ("workspace_ai_credentials", "workspace_ai_profiles"):
            try:
                rows = connection.execute(
                    f"SELECT DISTINCT workspace_id FROM {table}"
                ).fetchall()
            except sqlite3.Error:
                continue
            for row in rows:
                workspaces.add(str(row["workspace_id"]))
        return tuple(sorted(workspaces))
    finally:
        connection.close()
