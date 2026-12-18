"""Build contract-change infrastructure adapters (#736–#738)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.contract_change.access import TrustedWorkspaceAuthorizer
from application.contract_change.compare import CompareAndPersistContractChange
from application.contract_change.read import ReadContractChangeEvidence
from infrastructure.contract_change.oasdiff_change_source import OasdiffContractChangeSource
from infrastructure.contract_change.profile import PRODUCTION_PROFILE
from infrastructure.contract_change.runner import OfflineOasdiffRunner
from infrastructure.contract_change.spec_normalizer import OfflineSpecificationNormalizer
from infrastructure.contract_change.sql_evidence_store import SqlChangeEvidenceStore
from infrastructure.contract_change.sql_revision_store import SqlContractRevisionStore


def build_specification_normalizer() -> OfflineSpecificationNormalizer:
    """Return the offline OpenAPI/Swagger normalizer."""
    return OfflineSpecificationNormalizer()


@dataclass(frozen=True, slots=True)
class ContractChangeServices:
    """Wired normalizer, revision store, oasdiff source, and evidence reader."""

    normalizer: OfflineSpecificationNormalizer
    revisions: SqlContractRevisionStore
    source: OasdiffContractChangeSource
    evidence: SqlChangeEvidenceStore
    compare: CompareAndPersistContractChange
    reader: ReadContractChangeEvidence


def build_contract_change_services(
    path: Path, workspace_id: str
) -> ContractChangeServices:
    """Build workspace-scoped revision, compare, and evidence services."""
    normalizer = OfflineSpecificationNormalizer()
    revisions = SqlContractRevisionStore(path, workspace_id)
    evidence = SqlChangeEvidenceStore(path, workspace_id)
    source = OasdiffContractChangeSource(OfflineOasdiffRunner())
    authorizer = TrustedWorkspaceAuthorizer(workspace_id)
    compare = CompareAndPersistContractChange(
        workspace_id=workspace_id,
        revisions=revisions,
        normalizer=normalizer,
        source=source,
        evidence_store=evidence,
        authorizer=authorizer,
        profile=PRODUCTION_PROFILE,
    )
    reader = ReadContractChangeEvidence(
        workspace_id=workspace_id,
        reader=evidence,
        authorizer=authorizer,
    )
    return ContractChangeServices(
        normalizer=normalizer,
        revisions=revisions,
        source=source,
        evidence=evidence,
        compare=compare,
        reader=reader,
    )
