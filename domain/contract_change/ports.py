"""Ports for API contract normalization, revisions, and comparison (ADR 0021)."""

from __future__ import annotations

from typing import Protocol

from domain.contract_change.models import (
    ContractChangeEvidence,
    ContractDocumentInput,
    NormalizationFailure,
    NormalizationSuccess,
    NormalizedContractSpec,
)
from domain.contract_change.revisions import (
    ComparisonPairSelection,
    ComparisonProfileMetadata,
    ContractRevision,
    ContractRevisionDraft,
    ContractRevisionMetadata,
    EvidenceReadResult,
    StoredChangeEvidence,
)


class SpecificationNormalizer(Protocol):
    """Normalize a raw contract document to OpenAPI 3.x or refuse.

    Fakeable without converters or oasdiff. #735 does not ship a converter;
    Swagger 2.0 must yield ``NormalizationFailure(conversion_required)``.

    Relative-file companions travel on
    ``ContractDocumentInput.referenced_documents`` so #736 can bundle them
    without inventing a second port argument.
    """

    def normalize(
        self, document: ContractDocumentInput
    ) -> NormalizationSuccess | NormalizationFailure:
        """Return lossless success or a typed failure."""
        ...


class ContractChangeSource(Protocol):
    """Compare two lossless normalized specs; return evidence only.

    Direction is always baseline → candidate. Callers must pass specs from
    ``NormalizationSuccess`` only. No oasdiff types may appear here.
    """

    def compare(
        self,
        *,
        baseline: NormalizedContractSpec,
        candidate: NormalizedContractSpec,
    ) -> ContractChangeEvidence:
        """Compare *baseline* to *candidate* and return evidence.

        Implementations raise ``TransientComparisonError`` when the engine
        never produced verified findings (missing image, digest drift, or a
        spawn/daemon failure before the container ran). That error must not
        be persisted as durable evidence. A wall-clock timeout after the
        process started is a durable incomplete result (ADR 0021 D13).
        """
        ...


class ContractChangeAuthorizer(Protocol):
    """Trusted-workspace authorization for revision and evidence boundaries.

    ``workspace_id`` is the trusted context, never a client-supplied override.
    ``caller`` is the trusted project-access caller, never a request-body
    principal.
    """

    def permit(
        self,
        *,
        workspace_id: str,
        project_id: str,
        action: str,
        caller: object,
    ) -> bool:
        """Return whether *caller* may perform *action* on *project_id*."""
        ...


class ContractRevisionStore(Protocol):
    """Workspace-bound revision history and explicit pair selection (#737)."""

    def ingest(self, draft: ContractRevisionDraft) -> ContractRevision:
        """Insert a revision or return the existing row for the same fingerprint."""
        ...

    def ingest_reporting(
        self, draft: ContractRevisionDraft
    ) -> tuple[ContractRevision, bool]:
        """Insert or return the existing fingerprint match.

        The boolean is decided inside the store transaction: ``True`` only when
        this call inserted the revision row.
        """
        ...

    def get(self, revision_id: str) -> ContractRevision | None:
        """Return the revision in this workspace, or ``None``."""
        ...

    def list_history(
        self, *, project_id: str, contract_id: str
    ) -> tuple[ContractRevision, ...]:
        """Return revisions for one contract, oldest first."""
        ...

    def list_history_metadata(
        self, *, project_id: str, contract_id: str
    ) -> tuple[ContractRevisionMetadata, ...]:
        """Return oldest-first history without payload bytes."""
        ...

    def select_pair(
        self,
        *,
        project_id: str,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
    ) -> ComparisonPairSelection:
        """Record an explicit baseline → candidate selection."""
        ...

    def get_selection(
        self, *, project_id: str, contract_id: str
    ) -> ComparisonPairSelection | None:
        """Return the stored selection, or ``None`` when unset."""
        ...

    def attach_normalized(
        self,
        revision_id: str,
        *,
        normalized_bytes: bytes,
        normalized_fingerprint: str,
        normalizer_version: str = "normalizer.v1",
    ) -> ContractRevision | None:
        """Store normalized bytes for one normalizer version. ``None`` if missing."""
        ...


class ChangeEvidenceStore(Protocol):
    """Atomic durable evidence. Transient failures must not call this port."""

    def get_durable(
        self,
        *,
        project_id: str,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
        comparison_profile_id: str,
    ) -> StoredChangeEvidence | None:
        """Return the durable row for the idempotency key, or ``None``."""
        ...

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
        """Insert summary and items in one transaction, or return the existing row."""
        ...


class ChangeEvidenceReader(Protocol):
    """Read evidence for an explicit profile. No newest-profile fallback."""

    def get_comparison_evidence(
        self,
        *,
        project_id: str,
        contract_id: str,
        baseline_revision_id: str,
        candidate_revision_id: str,
        comparison_profile_id: str,
    ) -> EvidenceReadResult:
        """Return available, unavailable, or unknown for the exact profile."""
        ...
