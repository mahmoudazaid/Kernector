"""Build contract-change infrastructure adapters (#736)."""

from __future__ import annotations

from infrastructure.contract_change.spec_normalizer import OfflineSpecificationNormalizer


def build_specification_normalizer() -> OfflineSpecificationNormalizer:
    """Return the offline OpenAPI/Swagger normalizer."""
    return OfflineSpecificationNormalizer()
