"""Offline ownership-verified Chroma workspace layout migration (#448)."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from infrastructure.catalog.workspace import require_workspace_id
from infrastructure.config import ChromaSettings, Settings
from infrastructure.vectorstore.chroma import ChromaVectorStore
from infrastructure.vectorstore.workspace_path import (
    workspace_chroma_dir_name,
    workspace_chroma_persist_path,
)

LAYOUT_MARKER = ".kernector-chroma-workspace-layout-v1"
STAGING_DIRNAME = ".migrate-staging"


class ChromaMigrateError(RuntimeError):
    """Offline Chroma workspace migration failed."""


@dataclass(frozen=True, slots=True)
class ChromaMigrateResult:
    """Outcome of a migrate attempt."""

    owner_workspace_id: str
    published_path: Path
    chunk_count: int
    already_published: bool = False
    skipped_no_legacy: bool = False


def is_legacy_unscoped_root(root: Path) -> bool:
    """Return whether *root* looks like a pre-#448 unscoped Chroma persist tree."""
    if not root.is_dir():
        return False
    marker = root / LAYOUT_MARKER
    if marker.exists():
        return False
    vendor_names = ("chroma.sqlite3", "chroma.sqlite3-wal", "chroma.sqlite3-shm")
    if any((root / name).exists() for name in vendor_names):
        return True
    children = [p for p in root.iterdir() if not p.name.startswith(".")]
    if not children:
        return False
    hex_only = all(
        len(p.name) >= 2 and all(c in "0123456789abcdef" for c in p.name) and p.is_dir()
        for p in children
    )
    return not hex_only


def verify_historical_ownership(
    *,
    settings: Settings,
    claimed_owner: str,
) -> str:
    """Require *claimed_owner* to match env ``DOCUMENT_CATALOG_WORKSPACE_ID``."""
    try:
        claimed = require_workspace_id(claimed_owner)
    except ValueError as error:
        raise ChromaMigrateError(f"invalid --owner: {error}") from error
    env_raw = settings.document_catalog.workspace_id
    if env_raw is None or not str(env_raw).strip():
        raise ChromaMigrateError(
            "DOCUMENT_CATALOG_WORKSPACE_ID is required to verify historical ownership"
        )
    try:
        env_owner = require_workspace_id(str(env_raw))
    except ValueError as error:
        raise ChromaMigrateError(
            f"DOCUMENT_CATALOG_WORKSPACE_ID invalid: {error}"
        ) from error
    if claimed != env_owner:
        raise ChromaMigrateError(
            "ownership cannot be verified: --owner must equal "
            "DOCUMENT_CATALOG_WORKSPACE_ID"
        )
    return claimed


def _verify_staged_store(staged: Path, collection: str) -> int:
    """Open staged Chroma and return embedded chunk count.

    Uses ``count()`` rather than ``list_embedded_chunks()`` so Compose oneshot
    and already-published re-runs do not load embeddings into memory.
    """
    store = ChromaVectorStore(
        ChromaSettings(persist_path=staged, collection=collection)
    )
    return store.count()


def _legacy_root_fingerprint(root: Path, collection: str) -> str | None:
    """Fingerprint unscoped root via read-only SQLite (no Chroma open).

    Opening Chroma's PersistentClient writes the vendor DB and bumps mtime, so
    a fingerprint that includes mtime or that opens Chroma self-invalidates on
    every oneshot. Size + embedding count/max seq stay stable across restarts.
    """
    import sqlite3

    db = root / "chroma.sqlite3"
    if not db.is_file():
        return None
    st = db.stat()
    count = -1
    max_seq = ""
    try:
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as connection:
            row = connection.execute(
                """
                SELECT COUNT(e.id), MAX(e.seq_id)
                FROM embeddings e
                JOIN segments s ON e.segment_id = s.id
                JOIN collections c ON s.collection = c.id
                WHERE c.name = ?
                """,
                (collection,),
            ).fetchone()
            if row is None:
                count, max_seq_raw = 0, None
            else:
                count, max_seq_raw = int(row[0]), row[1]
            if max_seq_raw is None:
                max_seq = ""
            elif isinstance(max_seq_raw, (bytes, memoryview)):
                max_seq = bytes(max_seq_raw).hex()
            else:
                max_seq = str(max_seq_raw)
    except Exception:
        count = -1
        max_seq = ""
    return f"size={st.st_size};count={count};max_seq={max_seq}"


def _read_layout_marker(marker: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in marker.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def _write_layout_marker(
    marker: Path, *, owner: str, legacy_fingerprint: str | None
) -> None:
    lines = [f"owner={owner}"]
    if legacy_fingerprint is not None:
        lines.append(f"legacy_fingerprint={legacy_fingerprint}")
    marker.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _assert_legacy_fingerprint_unchanged(
    *,
    marker: Path,
    root: Path,
    collection: str,
) -> None:
    """Fail closed when the unscoped root changed after layout publish."""
    recorded = _read_layout_marker(marker).get("legacy_fingerprint")
    current = _legacy_root_fingerprint(root, collection)
    if recorded is None:
        if current is None:
            return
        # Pre-fingerprint markers: refuse rather than stamp a post-rollback root.
        raise ChromaMigrateError(
            "legacy Chroma root is still present but the layout marker has no "
            "legacy_fingerprint; refusing already_published after a possible "
            "rollback window"
        )
    if current is None:
        return
    if current != recorded:
        raise ChromaMigrateError(
            "legacy Chroma root changed after workspace layout publish "
            "(likely a rollback window wrote to the unscoped root); "
            "refusing already_published"
        )


def migrate_chroma_workspace(
    settings: Settings,
    *,
    claimed_owner: str,
) -> ChromaMigrateResult:
    """Stage → verify → publish legacy root into the owning workspace directory."""
    owner = verify_historical_ownership(
        settings=settings, claimed_owner=claimed_owner
    )
    root = settings.chroma.persist_path.resolve()
    collection = settings.chroma.collection
    target = workspace_chroma_persist_path(root, owner)
    marker = root / LAYOUT_MARKER

    if marker.exists():
        if not target.exists() or not any(target.iterdir()):
            raise ChromaMigrateError(
                "workspace layout marker exists but the published workspace store "
                "is missing or empty"
            )
        _assert_legacy_fingerprint_unchanged(
            marker=marker, root=root, collection=collection
        )
        count = _verify_staged_store(target, collection)
        return ChromaMigrateResult(
            owner_workspace_id=owner,
            published_path=target,
            chunk_count=count,
            already_published=True,
        )

    # Decide "already published" from the layout marker above. A non-empty
    # target alone is not enough: opening the workspace store before migrate
    # creates vendor files with zero chunks and must not write the marker.
    legacy_present = is_legacy_unscoped_root(root)
    if target.exists() and any(target.iterdir()):
        count = _verify_staged_store(target, collection)
        if legacy_present and count == 0:
            raise ChromaMigrateError(
                "workspace store already exists but is empty while legacy "
                "unscoped data is still present; refusing to publish marker"
            )
        if not legacy_present:
            _write_layout_marker(
                marker,
                owner=owner,
                legacy_fingerprint=_legacy_root_fingerprint(root, collection),
            )
            return ChromaMigrateResult(
                owner_workspace_id=owner,
                published_path=target,
                chunk_count=count,
                already_published=True,
            )
        # Non-empty target alongside legacy data: refuse so operators can
        # inspect both trees rather than silently skipping migration.
        raise ChromaMigrateError(
            "workspace store already exists while legacy unscoped data is still "
            "present; refusing to publish marker"
        )

    if not legacy_present:
        # Idempotent noop for fresh installs and Compose oneshot (#448/#486).
        return ChromaMigrateResult(
            owner_workspace_id=owner,
            published_path=target,
            chunk_count=0,
            skipped_no_legacy=True,
        )

    fingerprint = _legacy_root_fingerprint(root, collection)
    staging_root = root / STAGING_DIRNAME
    dir_name = workspace_chroma_dir_name(owner)
    staged = staging_root / dir_name
    if staging_root.exists():
        shutil.rmtree(staging_root)
    staging_root.mkdir(parents=True, exist_ok=True)

    staged.mkdir(parents=True, exist_ok=True)
    for child in root.iterdir():
        if child.name in {STAGING_DIRNAME, LAYOUT_MARKER, dir_name}:
            continue
        if child.name.startswith(".migrate-"):
            continue
        dest = staged / child.name
        if child.is_dir():
            shutil.copytree(child, dest)
        else:
            shutil.copy2(child, dest)

    try:
        chunk_count = _verify_staged_store(staged, collection)
    except Exception as error:
        shutil.rmtree(staging_root, ignore_errors=True)
        raise ChromaMigrateError(
            f"staged Chroma failed verification: {error}"
        ) from error

    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.rmtree(target)
    staged.rename(target)
    shutil.rmtree(staging_root, ignore_errors=True)
    _write_layout_marker(
        marker, owner=owner, legacy_fingerprint=fingerprint
    )
    return ChromaMigrateResult(
        owner_workspace_id=owner,
        published_path=target,
        chunk_count=chunk_count,
        already_published=False,
    )


def workspace_scoped_rebuild_hint(workspace_id: str) -> str:
    """Operator guidance when ownership cannot be verified."""
    return (
        f"Ownership unverified for workspace {workspace_id!r}. "
        "Do not migrate. Create an empty workspace Chroma directory, clear that "
        "workspace's READY catalog rows if needed, then re-ingest/re-sync/"
        "re-upload for that workspace only."
    )


def workspace_store_conflict_hint(workspace_id: str) -> str:
    """Operator guidance when an empty pre-opened workspace store blocks migrate."""
    return (
        f"Ownership for workspace {workspace_id!r} was verified, but an "
        "empty workspace-scoped Chroma directory already exists alongside "
        "legacy root data (common after the upgraded API/MCP/sync opens the "
        "store before migrate). Remove that empty workspace directory under "
        "CHROMA_PERSIST_PATH, stop API/MCP/sync processes, then rerun "
        "migrate. Do not clear READY catalog rows or re-ingest unless "
        "ownership is unverified."
    )


def workspace_store_nonempty_conflict_hint(workspace_id: str) -> str:
    """Operator guidance when a non-empty workspace store blocks migrate."""
    return (
        f"Ownership for workspace {workspace_id!r} was verified, but the "
        "workspace-scoped Chroma directory already holds post-upgrade chunks "
        "alongside legacy root data. Do not delete that directory: those "
        "vectors are the only copy for documents ingested after upgrade, and "
        "READY catalog rows are not re-ingested by sync. Stop API/MCP/sync, "
        "inspect both trees, then either merge legacy into the workspace "
        "store and publish the layout marker manually, or note the workspace "
        "store source ids, remove that directory only after clearing those "
        "READY catalog rows, rerun migrate, and re-ingest/re-sync those "
        "documents."
    )


def legacy_root_changed_hint(workspace_id: str) -> str:
    """Operator guidance when a rollback window mutated the unscoped root."""
    return (
        f"Workspace {workspace_id!r} layout was already published, but the "
        "unscoped Chroma root under CHROMA_PERSIST_PATH changed afterward "
        "(typical after rolling back to a pre-#448 image that writes the "
        "legacy root). Do not treat already_published as success. Stop "
        "API/MCP/sync, merge any new legacy-root documents into the "
        "workspace-scoped store (or clear those READY catalog rows and "
        "re-ingest), refresh the layout marker fingerprint only after both "
        "trees match, then rerun migrate."
    )


def is_ownership_migrate_error(message: str) -> bool:
    """Return True when *message* is an ownership-verification failure."""
    text = message.casefold()
    return (
        "ownership cannot be verified" in text
        or "document_catalog_workspace_id is required to verify historical ownership"
        in text
        or "document_catalog_workspace_id invalid" in text
        or "invalid --owner:" in text
    )


__all__ = (
    "ChromaMigrateError",
    "ChromaMigrateResult",
    "LAYOUT_MARKER",
    "STAGING_DIRNAME",
    "is_legacy_unscoped_root",
    "is_ownership_migrate_error",
    "migrate_chroma_workspace",
    "verify_historical_ownership",
    "legacy_root_changed_hint",
    "workspace_scoped_rebuild_hint",
    "workspace_store_conflict_hint",
    "workspace_store_nonempty_conflict_hint",
)
