"""Composition wiring for contract-change adapters (#736–#738)."""

from composition.contract_change.wiring import (
    ContractChangeServices,
    ContractRevisionUseCases,
    build_contract_change_services,
    build_contract_revision_use_cases,
    build_specification_normalizer,
)

__all__ = [
    "ContractChangeServices",
    "ContractRevisionUseCases",
    "build_contract_change_services",
    "build_contract_revision_use_cases",
    "build_specification_normalizer",
]
