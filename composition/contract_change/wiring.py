"""Build contract-change infrastructure adapters (#736–#738)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from application.contract_change.compare import CompareAndPersistContractChange
from application.contract_change.read import ReadContractChangeEvidence
from composition.auth.authorization import load_role_assignments
from composition.contract_change.authorizer import (
    AssignmentsFor,
    ProjectPermissionAuthorizer,
)
from domain.auth.authorization import AuthorizationPolicy, RoleAssignments
from domain.project.access import ProjectAccessCaller, ProjectAccessPolicy
from infrastructure.contract_change.oasdiff_change_source import OasdiffContractChangeSource
from infrastructure.contract_change.profile import PRODUCTION_PROFILE
from infrastructure.contract_change.runner import OfflineOasdiffRunner
from infrastructure.contract_change.spec_normalizer import OfflineSpecificationNormalizer
from infrastructure.contract_change.sql_evidence_store import SqlChangeEvidenceStore
from infrastructure.contract_change.sql_revision_store import SqlContractRevisionStore
from infrastructure.contract_change.workspace_scope import require_workspace_uuid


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
    path: Path,
    workspace_uuid: str,
    *,
    access_policy: ProjectAccessPolicy,
    authz_policy: AuthorizationPolicy,
    auth_store: object | None = None,
    assignments_for: AssignmentsFor | None = None,
) -> ContractChangeServices:
    """Build workspace-scoped revision, compare, and evidence services."""
    bound = require_workspace_uuid(workspace_uuid)
    if assignments_for is None:
        if auth_store is None:
            raise ValueError("auth_store or assignments_for is required")

        def _assignments_for(caller: ProjectAccessCaller) -> RoleAssignments:
            return load_role_assignments(auth_store, caller.principal.user_id)

        assignments_for = _assignments_for

    normalizer = OfflineSpecificationNormalizer()
    revisions = SqlContractRevisionStore(path, bound)
    evidence = SqlChangeEvidenceStore(path, bound)
    source = OasdiffContractChangeSource(OfflineOasdiffRunner())
    authorizer = ProjectPermissionAuthorizer(
        workspace_id=bound,
        access_policy=access_policy,
        authz_policy=authz_policy,
        assignments_for=assignments_for,
    )
    compare = CompareAndPersistContractChange(
        workspace_id=bound,
        revisions=revisions,
        normalizer=normalizer,
        source=source,
        evidence_store=evidence,
        authorizer=authorizer,
        profile=PRODUCTION_PROFILE,
    )
    reader = ReadContractChangeEvidence(
        workspace_id=bound,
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
