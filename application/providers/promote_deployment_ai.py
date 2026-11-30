"""Offline promotion of workspace AI storage to deployment scope (#520)."""

from __future__ import annotations

from domain.providers.errors import PromoteDeploymentAiError
from domain.providers.ports import DeploymentAiPromotionRepository
from domain.providers.promotion import (
    PromoteDeploymentAiResult,
    PromotionSettingsDefaults,
)

__all__ = [
    "PromoteDeploymentAi",
    "PromoteDeploymentAiError",
    "PromoteDeploymentAiResult",
    "PromotionSettingsDefaults",
    "DeploymentAiPromotionRepository",
]


class PromoteDeploymentAi:
    """Public promotion use case — does not open SQLite connections itself."""

    def __init__(self, *, repository: DeploymentAiPromotionRepository) -> None:
        self._repository = repository

    def execute(
        self,
        *,
        from_workspace: str | None,
        defaults: PromotionSettingsDefaults,
    ) -> PromoteDeploymentAiResult:
        claimed = None
        if from_workspace is not None:
            claimed = from_workspace.strip()
            if not claimed:
                raise PromoteDeploymentAiError("invalid --from-workspace")
        return self._repository.promote(from_workspace=claimed, defaults=defaults)
