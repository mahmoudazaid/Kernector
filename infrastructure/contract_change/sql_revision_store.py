"""SQLite contract revision store bound to one workspace (#737)."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from domain.contract_change.models import NormalizationFidelity
from domain.contract_change.revisions import (
    ComparisonPairSelection,
    ContractRevision,
    ContractRevisionDraft,
    ContractRevisionMetadata,
)
from infrastructure.catalog import _connection
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.contract_change.errors import ContractChangeStoreError
from infrastructure.contract_change.sql_codec import (
    dumps_provenance,
    dumps_refs,
    dumps_strings,
    loads_provenance,
    loads_refs,
    loads_strings,
)
from infrastructure.contract_change.workspace_scope import require_workspace_uuid

_MIGRATIONS = Path(__file__).resolve().parent / "migrations"


class SqlContractRevisionStore:
    """Persist contract revisions in a workspace-scoped SQLite file."""

    def __init__(self, path: Path, workspace_uuid: str) -> None:
        self._workspace_uuid = require_workspace_uuid(workspace_uuid)
        self._path = path
        try:
            apply_migrations(path, migrations_dir=_MIGRATIONS)
        except CatalogError as error:
            raise ContractChangeStoreError(
                f"could not apply contract-change migrations at {path}"
            ) from error

    def ingest(self, draft: ContractRevisionDraft) -> ContractRevision:
        """Return the existing revision for the same fingerprint, or insert one."""
        stored, _created = self.ingest_reporting(draft)
        return stored

    def ingest_reporting(
        self, draft: ContractRevisionDraft
    ) -> tuple[ContractRevision, bool]:
        """Insert or return the existing fingerprint match.

        Args:
            draft (ContractRevisionDraft): Revision bytes and provenance.

        Returns:
            tuple[ContractRevision, bool]: Stored revision and whether this
            call inserted the row. The flag is decided in the same transaction.

        Raises:
            ContractChangeStoreError: Persistence failed.
        """
        fingerprint = draft.content_fingerprint
        created = False
        revision_id: str | None = None
        with self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                existing = self._select_fingerprint(
                    connection,
                    project_id=draft.project_id,
                    contract_id=draft.contract_id,
                    content_fingerprint=fingerprint,
                )
                if existing is not None:
                    if draft.normalized_bytes is None:
                        connection.rollback()
                        return existing, False
                    version = draft.normalizer_version or "normalizer.v1"
                    attached = self._normalized_on(
                        connection, existing.revision_id, version
                    )
                    if attached is None:
                        connection.execute(
                            "INSERT INTO contract_revision_normalized ("
                            "revision_id, workspace_uuid, normalizer_version, "
                            "normalized_bytes, normalized_fingerprint"
                            ") VALUES (?, ?, ?, ?, ?)",
                            (
                                existing.revision_id,
                                self._workspace_uuid,
                                version,
                                draft.normalized_bytes,
                                draft.normalized_fingerprint,
                            ),
                        )
                        if (
                            version == "normalizer.v1"
                            and existing.normalized_bytes is None
                        ):
                            connection.execute(
                                "UPDATE contract_revisions SET normalized_bytes = ?, "
                                "normalized_fingerprint = ? "
                                "WHERE workspace_uuid = ? AND revision_id = ?",
                                (
                                    draft.normalized_bytes,
                                    draft.normalized_fingerprint,
                                    self._workspace_uuid,
                                    existing.revision_id,
                                ),
                            )
                        connection.commit()
                        return self._require(existing.revision_id), False
                    if attached != (
                        draft.normalized_bytes,
                        draft.normalized_fingerprint,
                    ):
                        connection.rollback()
                        raise ContractChangeStoreError(
                            "normalized bytes already attached and differ"
                        )
                    connection.rollback()
                    return existing, False
                revision_id = f"rev_{uuid.uuid4().hex}"
                created_at = datetime.now(UTC).isoformat()
                version = draft.normalizer_version
                column_bytes = (
                    draft.normalized_bytes if version == "normalizer.v1" else None
                )
                column_fingerprint = (
                    draft.normalized_fingerprint
                    if version == "normalizer.v1"
                    else None
                )
                connection.execute(
                    "INSERT INTO contract_revisions ("
                    "revision_id, workspace_uuid, project_id, contract_id, "
                    "content_fingerprint, original_bytes, referenced_documents_json, "
                    "provenance_json, normalized_bytes, normalized_fingerprint, created_at, "
                    "media_hint, declared_format, normalized_format, openapi_version, "
                    "fidelity, warnings_json, normalizer_version"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        revision_id,
                        self._workspace_uuid,
                        draft.project_id,
                        draft.contract_id,
                        fingerprint,
                        draft.original_bytes,
                        dumps_refs(draft.referenced_documents),
                        dumps_provenance(draft.provenance),
                        column_bytes,
                        column_fingerprint,
                        created_at,
                        draft.media_hint,
                        draft.declared_format,
                        draft.normalized_format,
                        draft.openapi_version,
                        None if draft.fidelity is None else draft.fidelity.value,
                        dumps_strings(draft.warnings) if draft.warnings else None,
                        draft.normalizer_version,
                    ),
                )
                if draft.normalized_bytes is not None:
                    connection.execute(
                        "INSERT INTO contract_revision_normalized ("
                        "revision_id, workspace_uuid, normalizer_version, "
                        "normalized_bytes, normalized_fingerprint"
                        ") VALUES (?, ?, ?, ?, ?)",
                        (
                            revision_id,
                            self._workspace_uuid,
                            version,
                            draft.normalized_bytes,
                            draft.normalized_fingerprint,
                        ),
                    )
                connection.commit()
                created = True
            except ContractChangeStoreError:
                connection.rollback()
                raise
            except sqlite3.IntegrityError:
                connection.rollback()
                raced = self._select_fingerprint(
                    connection,
                    project_id=draft.project_id,
                    contract_id=draft.contract_id,
                    content_fingerprint=fingerprint,
                )
                if raced is not None:
                    return raced, False
                raise ContractChangeStoreError("could not ingest contract revision")
            except sqlite3.Error as error:
                connection.rollback()
                raise ContractChangeStoreError(
                    f"could not write revisions at {self._path}"
                ) from error
            except Exception:
                connection.rollback()
                raise
        if revision_id is None:
            raise ContractChangeStoreError("revision missing after ingest")
        stored = self.get(revision_id)
        if stored is None:
            raise ContractChangeStoreError("revision missing after ingest")
        return stored, created

    def get(self, revision_id: str) -> ContractRevision | None:
        try:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT * FROM contract_revisions "
                    "WHERE workspace_uuid = ? AND revision_id = ?",
                    (self._workspace_uuid, revision_id),
                ).fetchone()
        except sqlite3.Error as error:
            raise ContractChangeStoreError(
                f"could not read revisions at {self._path}"
            ) from error
        if row is None:
            return None
        return _revision_from_row(row)

    def list_history(
        self, *, project_id: str, contract_id: str
    ) -> tuple[ContractRevision, ...]:
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    "SELECT * FROM contract_revisions "
                    "WHERE workspace_uuid = ? AND project_id = ? AND contract_id = ? "
                    "ORDER BY created_at ASC, revision_id ASC",
                    (self._workspace_uuid, project_id, contract_id),
                ).fetchall()
        except sqlite3.Error as error:
            raise ContractChangeStoreError(
                f"could not read revisions at {self._path}"
            ) from error
        return tuple(_revision_from_row(row) for row in rows)

    def list_history_metadata(
        self, *, project_id: str, contract_id: str
    ) -> tuple[ContractRevisionMetadata, ...]:
        """Return oldest-first history without original or normalized bytes.

        Args:
            project_id (str): Project identity.
            contract_id (str): Contract identity.

        Returns:
            tuple[ContractRevisionMetadata, ...]: Metadata rows, empty when none.

        Raises:
            ContractChangeStoreError: The history query failed.
        """
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    "SELECT revision_id, workspace_uuid, project_id, contract_id, "
                    "content_fingerprint, provenance_json, created_at, "
                    "normalized_fingerprint, media_hint, declared_format, "
                    "normalized_format, openapi_version, fidelity, warnings_json, "
                    "normalizer_version "
                    "FROM contract_revisions "
                    "WHERE workspace_uuid = ? AND project_id = ? AND contract_id = ? "
                    "ORDER BY created_at ASC, revision_id ASC",
                    (self._workspace_uuid, project_id, contract_id),
                ).fetchall()
        except sqlite3.Error as error:
            raise ContractChangeStoreError(
                f"could not read revisions at {self._path}"
            ) from error
        return tuple(_metadata_from_row(row) for row in rows)

    def select_pair(
        self,
        *,
        project_id: str,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
    ) -> ComparisonPairSelection:
        if baseline_revision_id == candidate_revision_id:
            raise ContractChangeStoreError(
                "baseline_revision_id and candidate_revision_id must differ"
            )
        baseline = self.get(baseline_revision_id)
        candidate = self.get(candidate_revision_id)
        if (
            baseline is None
            or candidate is None
            or baseline.project_id != project_id
            or candidate.project_id != project_id
            or baseline.contract_id != contract_id
            or candidate.contract_id != contract_id
        ):
            raise ContractChangeStoreError(
                "revision pair is outside the requested project and contract"
            )
        selection = ComparisonPairSelection(
            baseline_revision_id=baseline_revision_id,
            candidate_revision_id=candidate_revision_id,
            project_id=project_id,
            contract_id=contract_id,
        )
        with self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    "INSERT INTO comparison_pair_selections ("
                    "workspace_uuid, project_id, contract_id, "
                    "baseline_revision_id, candidate_revision_id"
                    ") VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT (workspace_uuid, project_id, contract_id) DO UPDATE SET "
                    "baseline_revision_id = excluded.baseline_revision_id, "
                    "candidate_revision_id = excluded.candidate_revision_id",
                    (
                        self._workspace_uuid,
                        project_id,
                        contract_id,
                        baseline_revision_id,
                        candidate_revision_id,
                    ),
                )
                connection.commit()
            except sqlite3.Error as error:
                connection.rollback()
                raise ContractChangeStoreError(
                    f"could not store pair selection at {self._path}"
                ) from error
            except Exception:
                connection.rollback()
                raise
        return selection

    def get_selection(
        self, *, project_id: str, contract_id: str
    ) -> ComparisonPairSelection | None:
        try:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT baseline_revision_id, candidate_revision_id "
                    "FROM comparison_pair_selections "
                    "WHERE workspace_uuid = ? AND project_id = ? AND contract_id = ?",
                    (self._workspace_uuid, project_id, contract_id),
                ).fetchone()
        except sqlite3.Error as error:
            raise ContractChangeStoreError(
                f"could not read pair selection at {self._path}"
            ) from error
        if row is None:
            return None
        return ComparisonPairSelection(
            baseline_revision_id=str(row["baseline_revision_id"]),
            candidate_revision_id=str(row["candidate_revision_id"]),
            project_id=project_id,
            contract_id=contract_id,
        )

    def attach_normalized(
        self,
        revision_id: str,
        *,
        normalized_bytes: bytes,
        normalized_fingerprint: str,
        normalizer_version: str = "normalizer.v1",
    ) -> ContractRevision | None:
        if not isinstance(normalizer_version, str) or not normalizer_version.strip():
            raise ContractChangeStoreError("normalizer_version must be a non-empty string")
        version = normalizer_version.strip()
        current = self.get(revision_id)
        if current is None:
            return None
        existing = self._normalized_for(revision_id, version)
        if existing is not None:
            if existing == (normalized_bytes, normalized_fingerprint):
                return current
            raise ContractChangeStoreError(
                "normalized bytes already attached and differ"
            )
        with self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    "INSERT INTO contract_revision_normalized ("
                    "revision_id, workspace_uuid, normalizer_version, "
                    "normalized_bytes, normalized_fingerprint"
                    ") VALUES (?, ?, ?, ?, ?)",
                    (
                        revision_id,
                        self._workspace_uuid,
                        version,
                        normalized_bytes,
                        normalized_fingerprint,
                    ),
                )
                if version == "normalizer.v1" and current.normalized_bytes is None:
                    connection.execute(
                        "UPDATE contract_revisions SET normalized_bytes = ?, "
                        "normalized_fingerprint = ? "
                        "WHERE workspace_uuid = ? AND revision_id = ? "
                        "AND normalized_bytes IS NULL",
                        (
                            normalized_bytes,
                            normalized_fingerprint,
                            self._workspace_uuid,
                            revision_id,
                        ),
                    )
                connection.commit()
            except sqlite3.IntegrityError:
                connection.rollback()
                raced = self._normalized_for(revision_id, version)
                stored = self.get(revision_id)
                if raced == (normalized_bytes, normalized_fingerprint):
                    return stored
                raise ContractChangeStoreError(
                    "normalized bytes already attached and differ"
                )
            except sqlite3.Error as error:
                connection.rollback()
                raise ContractChangeStoreError(
                    f"could not attach normalized bytes at {self._path}"
                ) from error
            except Exception:
                connection.rollback()
                raise
        stored = self.get(revision_id)
        attached = self._normalized_for(revision_id, version)
        if stored is None:
            return None
        if attached != (normalized_bytes, normalized_fingerprint):
            raise ContractChangeStoreError(
                "normalized bytes already attached and differ"
            )
        return stored

    def _normalized_on(
        self,
        connection: sqlite3.Connection,
        revision_id: str,
        normalizer_version: str,
    ) -> tuple[bytes, str] | None:
        row = connection.execute(
            "SELECT normalized_bytes, normalized_fingerprint "
            "FROM contract_revision_normalized "
            "WHERE workspace_uuid = ? AND revision_id = ? "
            "AND normalizer_version = ?",
            (self._workspace_uuid, revision_id, normalizer_version),
        ).fetchone()
        if row is None:
            return None
        return bytes(row["normalized_bytes"]), str(row["normalized_fingerprint"])

    def _normalized_for(
        self, revision_id: str, normalizer_version: str
    ) -> tuple[bytes, str] | None:
        try:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT normalized_bytes, normalized_fingerprint "
                    "FROM contract_revision_normalized "
                    "WHERE workspace_uuid = ? AND revision_id = ? "
                    "AND normalizer_version = ?",
                    (self._workspace_uuid, revision_id, normalizer_version),
                ).fetchone()
        except sqlite3.Error as error:
            raise ContractChangeStoreError(
                f"could not read normalized bytes at {self._path}"
            ) from error
        if row is None:
            return None
        return bytes(row["normalized_bytes"]), str(row["normalized_fingerprint"])

    def _require(self, revision_id: str) -> ContractRevision:
        stored = self.get(revision_id)
        if stored is None:
            raise ContractChangeStoreError("revision missing after update")
        return stored

    def _select_fingerprint(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        contract_id: str,
        content_fingerprint: str,
    ) -> ContractRevision | None:
        row = connection.execute(
            "SELECT * FROM contract_revisions "
            "WHERE workspace_uuid = ? AND project_id = ? AND contract_id = ? "
            "AND content_fingerprint = ?",
            (self._workspace_uuid, project_id, contract_id, content_fingerprint),
        ).fetchone()
        if row is None:
            return None
        return _revision_from_row(row)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        try:
            connection = _connection.connect(self._path)
        except sqlite3.Error as error:
            raise ContractChangeStoreError(
                f"could not open contract-change database at {self._path}"
            ) from error
        try:
            yield connection
        finally:
            connection.close()


def _optional_text(row: sqlite3.Row, name: str) -> str | None:
    if name not in row.keys():
        return None
    value = row[name]
    if value is None:
        return None
    return str(value)


def _revision_from_row(row: sqlite3.Row) -> ContractRevision:
    normalized = row["normalized_bytes"]
    normalized_fingerprint = row["normalized_fingerprint"]
    warnings_raw = _optional_text(row, "warnings_json")
    fidelity_raw = _optional_text(row, "fidelity")
    return ContractRevision(
        revision_id=str(row["revision_id"]),
        workspace_id=str(row["workspace_uuid"]),
        project_id=str(row["project_id"]),
        contract_id=str(row["contract_id"]),
        content_fingerprint=str(row["content_fingerprint"]),
        original_bytes=bytes(row["original_bytes"]),
        referenced_documents=loads_refs(str(row["referenced_documents_json"])),
        provenance=loads_provenance(str(row["provenance_json"])),
        created_at=datetime.fromisoformat(str(row["created_at"])),
        normalized_bytes=None if normalized is None else bytes(normalized),
        normalized_fingerprint=(
            None if normalized_fingerprint is None else str(normalized_fingerprint)
        ),
        media_hint=_optional_text(row, "media_hint"),  # type: ignore[arg-type]
        declared_format=_optional_text(row, "declared_format"),  # type: ignore[arg-type]
        normalized_format=_optional_text(row, "normalized_format"),  # type: ignore[arg-type]
        openapi_version=_optional_text(row, "openapi_version"),
        fidelity=None if fidelity_raw is None else NormalizationFidelity(fidelity_raw),
        warnings=() if warnings_raw is None else loads_strings(warnings_raw),
        normalizer_version=_optional_text(row, "normalizer_version"),
    )


def _metadata_from_row(row: sqlite3.Row) -> ContractRevisionMetadata:
    warnings_raw = _optional_text(row, "warnings_json")
    fidelity_raw = _optional_text(row, "fidelity")
    return ContractRevisionMetadata(
        revision_id=str(row["revision_id"]),
        workspace_id=str(row["workspace_uuid"]),
        project_id=str(row["project_id"]),
        contract_id=str(row["contract_id"]),
        content_fingerprint=str(row["content_fingerprint"]),
        provenance=loads_provenance(str(row["provenance_json"])),
        created_at=datetime.fromisoformat(str(row["created_at"])),
        normalized_fingerprint=_optional_text(row, "normalized_fingerprint"),
        media_hint=_optional_text(row, "media_hint"),  # type: ignore[arg-type]
        declared_format=_optional_text(row, "declared_format"),  # type: ignore[arg-type]
        normalized_format=_optional_text(row, "normalized_format"),  # type: ignore[arg-type]
        openapi_version=_optional_text(row, "openapi_version"),
        fidelity=None if fidelity_raw is None else NormalizationFidelity(fidelity_raw),
        warnings=() if warnings_raw is None else loads_strings(warnings_raw),
        normalizer_version=_optional_text(row, "normalizer_version"),
    )
