"""Migration 029 adds optional judge columns without backfilling (#576)."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

from infrastructure.catalog.sql_schema import apply_migrations

_SHIPPED = (
    Path(__file__).resolve().parents[3]
    / "infrastructure"
    / "catalog"
    / "migrations"
)


def _copy_migrations_through(dest: Path, *, max_version: int) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for file_path in sorted(_SHIPPED.glob("*.sql")):
        number = int(file_path.name.split("_", 1)[0])
        if number <= max_version:
            shutil.copy(file_path, dest / file_path.name)


def test_migration_029_leaves_judge_null(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    db_path = tmp_path / "catalog.sqlite"
    _copy_migrations_through(migrations, max_version=28)
    apply_migrations(db_path, migrations_dir=migrations)

    connection = sqlite3.connect(db_path)
    try:
        connection.execute(
            "INSERT INTO system_ai_defaults ("
            "id, chat_provider, chat_model, embedding_provider, embedding_model, "
            "created_at, updated_at, configuration_requires_attention"
            ") VALUES (1, 'openrouter', 'openai/gpt-4o-mini', 'openrouter', "
            "'openai/text-embedding-3-small', 't0', 't0', 0)"
        )
        connection.commit()
    finally:
        connection.close()

    _copy_migrations_through(migrations, max_version=29)
    apply_migrations(db_path, migrations_dir=migrations)

    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            "SELECT judge_provider, judge_model FROM system_ai_defaults WHERE id = 1"
        ).fetchone()
        assert row is not None
        assert row["judge_provider"] is None
        assert row["judge_model"] is None
        version = connection.execute(
            "SELECT version FROM schema_version"
        ).fetchone()[0]
        assert int(version) >= 29
    finally:
        connection.close()
