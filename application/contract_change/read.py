"""Read durable change evidence for an explicit comparison profile."""

from __future__ import annotations

from dataclasses import dataclass

from application.errors import InputRejectedError
from domain.contract_change.models import EvidenceAvailability
from domain.contract_change.ports import (
    ChangeEvidenceReader,
    ContractChangeAuthorizer,
)
from domain.contract_change.revisions import EvidenceReadResult
from domain.project.access import ProjectAccessCaller


@dataclass(frozen=True, slots=True)
class ReadContractChangeRequest:
    """Identity of one comparison. ``comparison_profile_id`` is required."""

    project_id: str
    contract_id: str
    baseline_revision_id: str
    candidate_revision_id: str
    comparison_profile_id: str
    caller: ProjectAccessCaller


class ReadContractChangeEvidence:
    """Wrap ``ChangeEvidenceReader`` with trusted-workspace authorization."""

    def __init__(
        self,
        *,
        workspace_id: str,
        reader: ChangeEvidenceReader,
        authorizer: ContractChangeAuthorizer,
    ) -> None:
        if not isinstance(workspace_id, str) or not workspace_id.strip():
            raise ValueError("workspace_id must be a non-empty string")
        self._workspace_id = workspace_id.strip()
        self._reader = reader
        self._authorizer = authorizer

    def execute(self, request: ReadContractChangeRequest) -> EvidenceReadResult:
        if not isinstance(request.comparison_profile_id, str) or not (
            request.comparison_profile_id.strip()
        ):
            raise InputRejectedError("comparison_profile_id is required")
        profile_id = request.comparison_profile_id.strip()
        if not self._authorizer.permit(
            workspace_id=self._workspace_id,
            project_id=request.project_id,
            action="read",
            caller=request.caller,
        ):
            return EvidenceReadResult(
                availability=EvidenceAvailability.UNAVAILABLE,
                comparison_profile_id=profile_id,
            )
        return self._reader.get_comparison_evidence(
            project_id=request.project_id,
            contract_id=request.contract_id,
            baseline_revision_id=request.baseline_revision_id,
            candidate_revision_id=request.candidate_revision_id,
            comparison_profile_id=profile_id,
        )
