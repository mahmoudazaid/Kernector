"""Ingest, list, get, and select workspace-scoped contract revisions (#737)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from application.errors import ContractRevisionNotFoundError, InputRejectedError
from domain.contract_change.models import (
    ContractDocumentInput,
    ContractDocumentProvenance,
    DeclaredFormat,
    MediaHint,
    NormalizationFailure,
    NormalizationSuccess,
    ReferencedContractDocument,
    fingerprint_contract_document,
)
from domain.contract_change.ports import ContractChangeAuthorizer, SpecificationNormalizer
from domain.contract_change.revisions import (
    ComparisonPairSelection,
    ContractRevision,
    ContractRevisionDraft,
    ContractRevisionMetadata,
)
from domain.errors import DomainValidationError
from domain.knowledge import SourceReference
from domain.project.access import ProjectAccessCaller

_CONTRACT_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_NORMALIZER_VERSION = "normalizer.v1"


class ProjectPresence(Protocol):
    """Trusted-workspace project existence check."""

    def exists(self, project_id: str) -> bool:
        """Return whether *project_id* exists in the bound workspace."""
        ...


class ContractRevisionStorePort(Protocol):
    """Subset of ``ContractRevisionStore`` used by the revision use cases."""

    def ingest(self, draft: ContractRevisionDraft) -> ContractRevision: ...

    def ingest_reporting(
        self, draft: ContractRevisionDraft
    ) -> tuple[ContractRevision, bool]: ...

    def get(self, revision_id: str) -> ContractRevision | None: ...

    def list_history(
        self, *, project_id: str, contract_id: str
    ) -> tuple[ContractRevision, ...]: ...

    def list_history_metadata(
        self, *, project_id: str, contract_id: str
    ) -> tuple[ContractRevisionMetadata, ...]: ...

    def select_pair(
        self,
        *,
        project_id: str,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
    ) -> ComparisonPairSelection: ...

    def get_selection(
        self, *, project_id: str, contract_id: str
    ) -> ComparisonPairSelection | None: ...


@dataclass(frozen=True, slots=True)
class IngestContractRevisionRequest:
    """Caller input for one contract document upload."""

    project_id: str
    contract_id: str
    original_bytes: bytes
    source_type: str
    source_id: str
    caller: ProjectAccessCaller
    media_hint: MediaHint = "unknown"
    declared_format: DeclaredFormat = "unknown"
    locator: str | None = None
    referenced_documents: tuple[ReferencedContractDocument, ...] = ()


@dataclass(frozen=True, slots=True)
class IngestContractRevisionResult:
    """Stored revision and whether this call created it."""

    revision: ContractRevision
    created: bool


@dataclass(frozen=True, slots=True)
class ListContractRevisionsRequest:
    """History identity for one contract."""

    project_id: str
    contract_id: str
    caller: ProjectAccessCaller


@dataclass(frozen=True, slots=True)
class GetContractRevisionRequest:
    """One stored revision identity."""

    project_id: str
    contract_id: str
    revision_id: str
    caller: ProjectAccessCaller


@dataclass(frozen=True, slots=True)
class SelectContractRevisionPairRequest:
    """Explicit baseline → candidate pair."""

    project_id: str
    contract_id: str
    baseline_revision_id: str
    candidate_revision_id: str
    caller: ProjectAccessCaller


@dataclass(frozen=True, slots=True)
class GetContractRevisionSelectionRequest:
    """Stored pair identity."""

    project_id: str
    contract_id: str
    caller: ProjectAccessCaller


def _require_contract_id(contract_id: str) -> str:
    if not isinstance(contract_id, str) or _CONTRACT_ID.fullmatch(contract_id) is None:
        raise InputRejectedError("contract_id is invalid")
    return contract_id


def _require_text(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputRejectedError(f"{name} is required")
    return value.strip()


class _RevisionAccess:
    """Shared fail-closed project and RBAC checks for revision use cases."""

    def __init__(
        self,
        *,
        workspace_id: str,
        projects: ProjectPresence,
        authorizer: ContractChangeAuthorizer,
    ) -> None:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("workspace_id must be a non-empty string")
        self._workspace_id = workspace_id.strip()
        self._projects = projects
        self._authorizer = authorizer

    def require(
        self,
        *,
        project_id: str,
        contract_id: str,
        caller: ProjectAccessCaller,
        action: str,
    ) -> tuple[str, str]:
        project = _require_text(project_id, "project_id")
        contract = _require_contract_id(contract_id)
        if not self._projects.exists(project):
            raise ContractRevisionNotFoundError("revision not found")
        if not self._authorizer.permit(
            workspace_id=self._workspace_id,
            project_id=project,
            action=action,
            caller=caller,
        ):
            raise ContractRevisionNotFoundError("revision not found")
        return project, contract


class IngestContractRevision:
    """Normalize a contract document and persist only ``NormalizationSuccess``."""

    def __init__(
        self,
        *,
        workspace_id: str,
        revisions: ContractRevisionStorePort,
        normalizer: SpecificationNormalizer,
        projects: ProjectPresence,
        authorizer: ContractChangeAuthorizer,
    ) -> None:
        self._access = _RevisionAccess(
            workspace_id=workspace_id, projects=projects, authorizer=authorizer
        )
        self._revisions = revisions
        self._normalizer = normalizer

    def execute(self, request: IngestContractRevisionRequest) -> IngestContractRevisionResult:
        """Persist a new revision or return the existing fingerprint match.

        Args:
            request (IngestContractRevisionRequest): Upload bytes and provenance.

        Returns:
            IngestContractRevisionResult: Stored revision and created flag.

        Raises:
            ContractRevisionNotFoundError: Project missing or caller is denied.
            InputRejectedError: Input invalid or normalization failed.
        """
        project_id, contract_id = self._access.require(
            project_id=request.project_id,
            contract_id=request.contract_id,
            caller=request.caller,
            action="write",
        )
        source_type = _require_text(request.source_type, "source_type")
        source_id = _require_text(request.source_id, "source_id")
        try:
            provenance = ContractDocumentProvenance(
                source_kind="upload",
                locator=request.locator,
                captured_at=datetime.now(UTC),
                source_reference=SourceReference(
                    source_id=source_id, source_type=source_type
                ),
            )
            document = ContractDocumentInput(
                raw_bytes=request.original_bytes,
                media_hint=request.media_hint,
                declared_format=request.declared_format,
                content_fingerprint=fingerprint_contract_document(
                    request.original_bytes, request.referenced_documents
                ),
                provenance=provenance,
                referenced_documents=request.referenced_documents,
            )
        except DomainValidationError as error:
            raise InputRejectedError("contract document is invalid") from error
        outcome = self._normalizer.normalize(document)
        if isinstance(outcome, NormalizationFailure) or not isinstance(
            outcome, NormalizationSuccess
        ):
            raise InputRejectedError("normalization failed")
        spec = outcome.spec
        stored, created = self._revisions.ingest_reporting(
            ContractRevisionDraft(
                project_id=project_id,
                contract_id=contract_id,
                original_bytes=request.original_bytes,
                provenance=provenance,
                referenced_documents=request.referenced_documents,
                normalized_bytes=spec.normalized_bytes,
                normalized_fingerprint=spec.normalized_fingerprint,
                normalizer_version=_NORMALIZER_VERSION,
                media_hint=request.media_hint,
                declared_format=request.declared_format,
                normalized_format=spec.normalized_format,
                openapi_version=spec.openapi_version,
                fidelity=spec.fidelity,
                warnings=spec.warnings,
            )
        )
        return IngestContractRevisionResult(revision=stored, created=created)


class ListContractRevisions:
    """Return oldest-first revision metadata for one contract."""

    def __init__(
        self,
        *,
        workspace_id: str,
        revisions: ContractRevisionStorePort,
        projects: ProjectPresence,
        authorizer: ContractChangeAuthorizer,
    ) -> None:
        self._access = _RevisionAccess(
            workspace_id=workspace_id, projects=projects, authorizer=authorizer
        )
        self._revisions = revisions

    def execute(
        self, request: ListContractRevisionsRequest
    ) -> tuple[ContractRevisionMetadata, ...]:
        """List stored revisions oldest first.

        Args:
            request (ListContractRevisionsRequest): Contract identity and caller.

        Returns:
            tuple[ContractRevisionMetadata, ...]: History without payload bytes.

        Raises:
            ContractRevisionNotFoundError: Project missing or caller is denied.
        """
        project_id, contract_id = self._access.require(
            project_id=request.project_id,
            contract_id=request.contract_id,
            caller=request.caller,
            action="read",
        )
        return self._revisions.list_history_metadata(
            project_id=project_id, contract_id=contract_id
        )


class GetContractRevision:
    """Return one stored revision in the requested project and contract."""

    def __init__(
        self,
        *,
        workspace_id: str,
        revisions: ContractRevisionStorePort,
        projects: ProjectPresence,
        authorizer: ContractChangeAuthorizer,
    ) -> None:
        self._access = _RevisionAccess(
            workspace_id=workspace_id, projects=projects, authorizer=authorizer
        )
        self._revisions = revisions

    def execute(self, request: GetContractRevisionRequest) -> ContractRevision:
        """Load one revision.

        Args:
            request (GetContractRevisionRequest): Revision identity and caller.

        Returns:
            ContractRevision: The stored revision.

        Raises:
            ContractRevisionNotFoundError: The revision is missing or out of scope.
        """
        project_id, contract_id = self._access.require(
            project_id=request.project_id,
            contract_id=request.contract_id,
            caller=request.caller,
            action="read",
        )
        revision_id = _require_text(request.revision_id, "revision_id")
        stored = self._revisions.get(revision_id)
        if (
            stored is None
            or stored.project_id != project_id
            or stored.contract_id != contract_id
        ):
            raise ContractRevisionNotFoundError("revision not found")
        return stored


class SelectContractRevisionPair:
    """Record an explicit current → proposed pair. No newest fallback."""

    def __init__(
        self,
        *,
        workspace_id: str,
        revisions: ContractRevisionStorePort,
        projects: ProjectPresence,
        authorizer: ContractChangeAuthorizer,
    ) -> None:
        self._access = _RevisionAccess(
            workspace_id=workspace_id, projects=projects, authorizer=authorizer
        )
        self._revisions = revisions

    def execute(
        self, request: SelectContractRevisionPairRequest
    ) -> ComparisonPairSelection:
        """Store the named pair.

        Args:
            request (SelectContractRevisionPairRequest): Two revision ids.

        Returns:
            ComparisonPairSelection: The stored selection.

        Raises:
            InputRejectedError: Ids are identical, missing, or mismatched.
        """
        project_id, contract_id = self._access.require(
            project_id=request.project_id,
            contract_id=request.contract_id,
            caller=request.caller,
            action="write",
        )
        baseline_id = _require_text(request.baseline_revision_id, "baseline_revision_id")
        candidate_id = _require_text(
            request.candidate_revision_id, "candidate_revision_id"
        )
        if baseline_id == candidate_id:
            raise InputRejectedError("revision ids must differ")
        baseline = self._revisions.get(baseline_id)
        candidate = self._revisions.get(candidate_id)
        if (
            baseline is None
            or candidate is None
            or baseline.project_id != project_id
            or candidate.project_id != project_id
            or baseline.contract_id != contract_id
            or candidate.contract_id != contract_id
        ):
            raise InputRejectedError("revision selection is invalid")
        try:
            return self._revisions.select_pair(
                project_id=project_id,
                contract_id=contract_id,
                baseline_revision_id=baseline_id,
                candidate_revision_id=candidate_id,
            )
        except DomainValidationError as error:
            raise InputRejectedError("revision selection is invalid") from error


class GetContractRevisionSelection:
    """Return the stored pair, or fail closed when unset."""

    def __init__(
        self,
        *,
        workspace_id: str,
        revisions: ContractRevisionStorePort,
        projects: ProjectPresence,
        authorizer: ContractChangeAuthorizer,
    ) -> None:
        self._access = _RevisionAccess(
            workspace_id=workspace_id, projects=projects, authorizer=authorizer
        )
        self._revisions = revisions

    def execute(
        self, request: GetContractRevisionSelectionRequest
    ) -> ComparisonPairSelection:
        """Load the stored selection.

        Args:
            request (GetContractRevisionSelectionRequest): Contract identity.

        Returns:
            ComparisonPairSelection: The stored pair.

        Raises:
            ContractRevisionNotFoundError: Selection is unset, the project is
            missing, or the caller is denied.
        """
        project_id, contract_id = self._access.require(
            project_id=request.project_id,
            contract_id=request.contract_id,
            caller=request.caller,
            action="read",
        )
        stored = self._revisions.get_selection(
            project_id=project_id, contract_id=contract_id
        )
        if stored is None:
            raise ContractRevisionNotFoundError("revision not found")
        return stored
