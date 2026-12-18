"""Atomic SQLite store and reader for durable change evidence (#738)."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from domain.contract_change.models import (
    ChangeCategory,
    ChangeStatus,
    CompatibilityClassification,
    Completeness,
    ContractChangeEvidence,
    ContractChangeItem,
    EvidenceAvailability,
    UnknownReasonCode,
)
from domain.contract_change.revisions import (
    ComparisonProfileMetadata,
    EvidenceReadResult,
    StoredChangeEvidence,
    availability_for_evidence,
)
from infrastructure.catalog import _connection
from infrastructure.catalog.errors import CatalogError
from infrastructure.catalog.sql_schema import apply_migrations
from infrastructure.contract_change.errors import ContractChangeStoreError
from infrastructure.contract_change.sql_codec import dumps_strings, loads_strings
from infrastructure.contract_change.workspace_scope import require_workspace_uuid

_MIGRATIONS = Path(__file__).resolve().parent / "migrations"
_SCHEMA_VERSION = 2


class SqlChangeEvidenceStore:
    """Persist and read durable evidence for one trusted workspace."""

    def __init__(self, path: Path, workspace_uuid: str) -> None:
        self._workspace_uuid = require_workspace_uuid(workspace_uuid)
        self._path = path
        try:
            apply_migrations(path, migrations_dir=_MIGRATIONS)
        except CatalogError as error:
            raise ContractChangeStoreError(
                f"could not apply contract-change migrations at {path}"
            ) from error

    def get_durable(
        self,
        *,
        project_id: str,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
        comparison_profile_id: str,
    ) -> StoredChangeEvidence | None:
        try:
            with self._connect() as connection:
                return self._load(
                    connection,
                    project_id=project_id,
                    contract_id=contract_id,
                    baseline_revision_id=baseline_revision_id,
                    candidate_revision_id=candidate_revision_id,
                    comparison_profile_id=comparison_profile_id,
                )
        except sqlite3.Error as error:
            raise ContractChangeStoreError(
                f"could not read evidence at {self._path}"
            ) from error

    def persist_durable(
        self,
        *,
        project_id: str,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
        comparison_profile_id: str,
        evidence: ContractChangeEvidence,
        profile: ComparisonProfileMetadata,
    ) -> StoredChangeEvidence:
        """Write summary and items atomically, or return the committed row."""
        if profile.comparison_profile_id != comparison_profile_id:
            raise ContractChangeStoreError(
                "comparison_profile_id does not match profile metadata"
            )
        record = StoredChangeEvidence(
            workspace_id=self._workspace_uuid,
            project_id=project_id,
            contract_id=contract_id,
            baseline_revision_id=baseline_revision_id,
            candidate_revision_id=candidate_revision_id,
            comparison_profile_id=comparison_profile_id,
            schema_version=_SCHEMA_VERSION,
            evidence=evidence,
        )
        evidence_id = f"ev_{uuid.uuid4().hex}"
        with self._connect() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                existing = self._load(
                    connection,
                    project_id=project_id,
                    contract_id=contract_id,
                    baseline_revision_id=baseline_revision_id,
                    candidate_revision_id=candidate_revision_id,
                    comparison_profile_id=comparison_profile_id,
                )
                if existing is not None:
                    connection.rollback()
                    return existing
                self._insert_summary(
                    connection,
                    evidence_id=evidence_id,
                    record=record,
                    profile=profile,
                )
                self._insert_items(
                    connection,
                    evidence_id=evidence_id,
                    project_id=project_id,
                    contract_id=contract_id,
                    items=evidence.changes,
                )
                connection.commit()
            except sqlite3.IntegrityError:
                connection.rollback()
                raced = self._load(
                    connection,
                    project_id=project_id,
                    contract_id=contract_id,
                    baseline_revision_id=baseline_revision_id,
                    candidate_revision_id=candidate_revision_id,
                    comparison_profile_id=comparison_profile_id,
                )
                if raced is not None:
                    return raced
                raise ContractChangeStoreError("could not persist change evidence")
            except sqlite3.Error as error:
                connection.rollback()
                raise ContractChangeStoreError(
                    f"could not write evidence at {self._path}"
                ) from error
            except Exception:
                connection.rollback()
                raise
        stored = self.get_durable(
            project_id=project_id,
            contract_id=contract_id,
            baseline_revision_id=baseline_revision_id,
            candidate_revision_id=candidate_revision_id,
            comparison_profile_id=comparison_profile_id,
        )
        if stored is None:
            raise ContractChangeStoreError("evidence missing after persist")
        return stored

    def get_comparison_evidence(
        self,
        *,
        project_id: str,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
        comparison_profile_id: str,
    ) -> EvidenceReadResult:
        """Read one explicit profile. A missing profile is unavailable."""
        if not comparison_profile_id.strip():
            raise ContractChangeStoreError("comparison_profile_id is required")
        stored = self.get_durable(
            project_id=project_id,
            contract_id=contract_id,
            baseline_revision_id=baseline_revision_id,
            candidate_revision_id=candidate_revision_id,
            comparison_profile_id=comparison_profile_id,
        )
        if stored is None:
            return EvidenceReadResult(
                availability=EvidenceAvailability.UNAVAILABLE,
                comparison_profile_id=comparison_profile_id,
            )
        availability = availability_for_evidence(stored.evidence)
        return EvidenceReadResult(
            availability=availability,
            evidence=stored.evidence,
            comparison_profile_id=comparison_profile_id,
        )

    def _insert_summary(
        self,
        connection: sqlite3.Connection,
        *,
        evidence_id: str,
        record: StoredChangeEvidence,
        profile: ComparisonProfileMetadata,
    ) -> None:
        evidence = record.evidence
        connection.execute(
            "INSERT INTO change_evidence ("
            "evidence_id, workspace_uuid, project_id, contract_id, "
            "baseline_revision_id, candidate_revision_id, comparison_profile_id, "
            "schema_version, outcome_class, baseline_fingerprint, candidate_fingerprint, "
            "classification, change_status, completeness, detector, direction, "
            "reason_code, engine_name, engine_version, normalization_warnings_json, "
            "comparison_limitations_json, failed_side, failure_message, image_digest, "
            "mapper_version, normalizer_version, coverage_matrix_id, created_at"
            ") VALUES ("
            "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?"
            ")",
            (
                evidence_id,
                self._workspace_uuid,
                record.project_id,
                record.contract_id,
                record.baseline_revision_id,
                record.candidate_revision_id,
                record.comparison_profile_id,
                record.schema_version,
                "durable",
                evidence.baseline_fingerprint,
                evidence.candidate_fingerprint,
                evidence.classification.value,
                evidence.change_status.value,
                evidence.completeness.value,
                evidence.detector,
                evidence.direction,
                None if evidence.reason_code is None else evidence.reason_code.value,
                evidence.engine_name,
                evidence.engine_version,
                dumps_strings(evidence.normalization_warnings),
                dumps_strings(evidence.comparison_limitations),
                evidence.failed_side,
                evidence.failure_message,
                profile.image_digest,
                profile.mapper_version,
                profile.normalizer_version,
                profile.coverage_matrix_id,
                datetime.now(UTC).isoformat(),
            ),
        )

    def _insert_items(
        self,
        connection: sqlite3.Connection,
        *,
        evidence_id: str,
        project_id: str,
        contract_id: str,
        items: tuple[ContractChangeItem, ...],
    ) -> None:
        for position, item in enumerate(items):
            connection.execute(
                "INSERT INTO change_evidence_items ("
                "evidence_id, position, workspace_uuid, project_id, contract_id, "
                "change_id, location, classification, severity, summary, provenance, "
                "category, operation, field_path, previous_value, new_value"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    evidence_id,
                    position,
                    self._workspace_uuid,
                    project_id,
                    contract_id,
                    item.change_id,
                    item.location,
                    item.classification.value,
                    item.severity,
                    item.summary,
                    item.provenance,
                    None if item.category is None else item.category.value,
                    item.operation,
                    item.field_path,
                    item.previous_value,
                    item.new_value,
                ),
            )

    def _load(
        self,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
        comparison_profile_id: str,
    ) -> StoredChangeEvidence | None:
        row = connection.execute(
            "SELECT * FROM change_evidence "
            "WHERE workspace_uuid = ? AND project_id = ? AND contract_id = ? "
            "AND baseline_revision_id = ? AND candidate_revision_id = ? "
            "AND comparison_profile_id = ? AND outcome_class = 'durable'",
            (
                self._workspace_uuid,
                project_id,
                contract_id,
                baseline_revision_id,
                candidate_revision_id,
                comparison_profile_id,
            ),
        ).fetchone()
        if row is None:
            return None
        items = connection.execute(
            "SELECT * FROM change_evidence_items WHERE evidence_id = ? "
            "ORDER BY position ASC",
            (row["evidence_id"],),
        ).fetchall()
        evidence = _evidence_from_rows(row, items)
        return StoredChangeEvidence(
            workspace_id=str(row["workspace_uuid"]),
            project_id=str(row["project_id"]),
            contract_id=str(row["contract_id"]),
            baseline_revision_id=str(row["baseline_revision_id"]),
            candidate_revision_id=str(row["candidate_revision_id"]),
            comparison_profile_id=str(row["comparison_profile_id"]),
            schema_version=int(row["schema_version"]),
            evidence=evidence,
        )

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


def _evidence_from_rows(
    row: sqlite3.Row, item_rows: list[sqlite3.Row]
) -> ContractChangeEvidence:
    reason = row["reason_code"]
    category_of = ChangeCategory
    changes = tuple(
        ContractChangeItem(
            change_id=str(item["change_id"]),
            location=str(item["location"]),
            classification=CompatibilityClassification(str(item["classification"])),
            severity=str(item["severity"]),  # type: ignore[arg-type]
            summary=str(item["summary"]),
            provenance=str(item["provenance"]),
            category=(
                None
                if item["category"] is None
                else category_of(str(item["category"]))
            ),
            operation=item["operation"],
            field_path=item["field_path"],
            previous_value=item["previous_value"],
            new_value=item["new_value"],
        )
        for item in item_rows
    )
    return ContractChangeEvidence(
        baseline_fingerprint=str(row["baseline_fingerprint"]),
        candidate_fingerprint=str(row["candidate_fingerprint"]),
        classification=CompatibilityClassification(str(row["classification"])),
        change_status=ChangeStatus(str(row["change_status"])),
        completeness=Completeness(str(row["completeness"])),
        detector=str(row["detector"]),
        reason_code=None if reason is None else UnknownReasonCode(str(reason)),
        changes=changes,
        direction="baseline_to_candidate",
        engine_name=row["engine_name"],
        engine_version=row["engine_version"],
        normalization_warnings=loads_strings(str(row["normalization_warnings_json"])),
        comparison_limitations=loads_strings(str(row["comparison_limitations_json"])),
        failed_side=row["failed_side"],
        failure_message=row["failure_message"],
    )
