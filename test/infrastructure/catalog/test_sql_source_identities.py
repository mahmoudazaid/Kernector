"""Tests for the SQL source identity store."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from domain.knowledge import SourceIdentity, SourceReference, SourceType
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations, current_schema_version
from infrastructure.catalog.sql_source_identities import SqlSourceIdentityStore

FIRST = datetime(2024, 1, 1, tzinfo=UTC)
LATER = FIRST + timedelta(hours=1)
REMOVED_AT = FIRST + timedelta(hours=2)


def _ref(source_id: str = "file-1") -> SourceReference:
    return SourceReference(source_id, SourceType.GOOGLE_DRIVE)


def _identity(
    source_id: str = "file-1",
    *,
    connector_id: str = "conn-1",
    external_id: str | None = "gdrive:file:abc",
    locator: str = "notes.txt",
    state: str = "active",
    first_seen_at: datetime = FIRST,
    last_seen_at: datetime = LATER,
    removed_at: datetime | None = None,
    scope: str = "gdrive:root:folder1",
) -> SourceIdentity:
    return SourceIdentity(
        reference=_ref(source_id),
        connector_id=connector_id,
        scope=scope,
        external_id=external_id,
        locator=locator,
        state=state,  # type: ignore[arg-type]
        first_seen_at=first_seen_at,
        last_seen_at=last_seen_at,
        removed_at=removed_at,
    )


def test_migration_creates_source_identities_table(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    apply_migrations(path)
    assert current_schema_version(path) == 29


def test_upsert_and_for_connection_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlSourceIdentityStore(path, "ws-a")
    store.upsert(_identity())
    rows = store.for_connection("conn-1")
    assert len(rows) == 1
    assert rows[0].reference == _ref()
    assert rows[0].external_id == "gdrive:file:abc"
    assert rows[0].state == "active"


def test_for_connection_returns_active_and_removed(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlSourceIdentityStore(path, "ws-a")
    store.upsert(_identity("a", external_id="gdrive:file:a"))
    store.upsert(
        _identity(
            "b",
            external_id="gdrive:file:b",
            locator="other.txt",
            state="removed",
            removed_at=REMOVED_AT,
        )
    )
    rows = store.for_connection("conn-1")
    assert {row.reference.source_id: row.state for row in rows} == {
        "a": "active",
        "b": "removed",
    }


def test_workspace_isolation(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store_a = SqlSourceIdentityStore(path, "ws-a")
    store_b = SqlSourceIdentityStore(path, "ws-b")
    store_a.upsert(_identity())
    assert store_a.for_connection("conn-1")
    assert store_b.for_connection("conn-1") == ()


def test_external_id_uniqueness_within_connection(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlSourceIdentityStore(path, "ws-a")
    store.upsert(_identity("a", external_id="gdrive:file:same"))
    with pytest.raises(CatalogError, match="external_id"):
        store.upsert(_identity("b", external_id="gdrive:file:same", locator="other.txt"))


def test_duplicate_locators_allowed_when_external_ids_differ(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlSourceIdentityStore(path, "ws-a")
    store.upsert(_identity("a", external_id="gdrive:file:1", locator="same.txt"))
    store.upsert(_identity("b", external_id="gdrive:file:2", locator="same.txt"))
    assert len(store.for_connection("conn-1")) == 2


def test_active_locator_unique_when_external_id_absent(tmp_path: Path) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlSourceIdentityStore(path, "ws-a")
    store.upsert(_identity("a", external_id=None, locator="same.txt"))
    with pytest.raises(CatalogError):
        store.upsert(_identity("b", external_id=None, locator="same.txt"))


def test_tombstone_upsert_is_idempotent_and_preserves_first_seen(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalog.sqlite"
    store = SqlSourceIdentityStore(path, "ws-a")
    store.upsert(_identity(first_seen_at=FIRST, last_seen_at=LATER))
    store.upsert(
        _identity(
            state="removed",
            removed_at=REMOVED_AT,
            first_seen_at=LATER,
            last_seen_at=REMOVED_AT,
            locator="notes.txt",
        )
    )
    removed = store.for_connection("conn-1")[0]
    assert removed.state == "removed"
    assert removed.first_seen_at == FIRST
    assert removed.removed_at == REMOVED_AT

    store.upsert(
        _identity(
            state="active",
            removed_at=None,
            first_seen_at=REMOVED_AT,
            last_seen_at=REMOVED_AT + timedelta(minutes=1),
            locator="restored.txt",
        )
    )
    restored = store.for_connection("conn-1")[0]
    assert restored.state == "active"
    assert restored.removed_at is None
    assert restored.first_seen_at == FIRST
    assert restored.locator == "restored.txt"
