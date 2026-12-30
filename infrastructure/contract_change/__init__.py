"""Infrastructure adapters for API contract change (#736–#738, ADR 0021)."""

from infrastructure.contract_change.oasdiff_change_source import OasdiffContractChangeSource
from infrastructure.contract_change.profile import (
    COMPARISON_PROFILE_ID,
    PRODUCTION_PROFILE,
)
from infrastructure.contract_change.runner import OfflineOasdiffRunner
from infrastructure.contract_change.spec_normalizer import OfflineSpecificationNormalizer
from infrastructure.contract_change.sql_evidence_store import SqlChangeEvidenceStore
from infrastructure.contract_change.sql_revision_store import SqlContractRevisionStore

__all__ = [
    "COMPARISON_PROFILE_ID",
    "PRODUCTION_PROFILE",
    "OfflineOasdiffRunner",
    "OfflineSpecificationNormalizer",
    "OasdiffContractChangeSource",
    "SqlChangeEvidenceStore",
    "SqlContractRevisionStore",
]
