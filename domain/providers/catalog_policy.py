"""Provider-agnostic catalog reconcile policy (#549).

Selected by the refresh use case and passed into persistence. Descriptors stay
policy-free; SQL must not branch on provider IDs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

MissingModelsMode = Literal["soft_unavailable", "hard_delete"]


@dataclass(frozen=True, slots=True)
class CatalogReconcilePolicy:
    """Immutable knobs for applying a complete catalog snapshot."""

    new_models_enabled: bool
    missing_models: MissingModelsMode

    def __post_init__(self) -> None:
        if self.missing_models not in {"soft_unavailable", "hard_delete"}:
            raise ValueError("missing_models must be soft_unavailable or hard_delete")


OPENROUTER_CATALOG_POLICY = CatalogReconcilePolicy(
    new_models_enabled=False,
    missing_models="soft_unavailable",
)

OLLAMA_CATALOG_POLICY = CatalogReconcilePolicy(
    new_models_enabled=True,
    missing_models="hard_delete",
)
