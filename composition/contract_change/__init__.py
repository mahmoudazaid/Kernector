"""Composition wiring for contract-change adapters (#736–#738)."""

from composition.contract_change.wiring import (
    ContractChangeServices,
    build_contract_change_services,
    build_specification_normalizer,
)

__all__ = [
    "ContractChangeServices",
    "build_contract_change_services",
    "build_specification_normalizer",
]
