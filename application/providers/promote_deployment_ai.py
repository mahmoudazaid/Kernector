"""Offline promotion of workspace AI storage to deployment scope (#520)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "PromoteDeploymentAi",
    "PromoteDeploymentAiError",
    "PromoteDeploymentAiResult",
    "PromotionSettingsDefaults",
    "DeploymentAiPromotionRepository",
]


class PromoteDeploymentAiError(RuntimeError):
    """Promotion failed with a sanitized, actionable message (no secrets)."""


@dataclass(frozen=True, slots=True)
class PromoteDeploymentAiResult:
    """Outcome of a promote attempt (never includes secrets)."""

    completed: bool
    source_workspace_id: str | None
    already_completed: bool = False
    credentials_promoted: int = 0
    configuration_written: bool = False


@dataclass(frozen=True, slots=True)
class PromotionSettingsDefaults:
    """Trusted Settings-derived defaults for fields absent from legacy profiles."""

    provider_timeout_by_provider: dict[str, float]
    ollama_base_url: str | None
    ollama_default_model: str | None
    ollama_timeout: float
    ollama_probe_timeout: float


class DeploymentAiPromotionRepository(Protocol):
    """Private transactional seam: one connection under BEGIN IMMEDIATE."""

    def promote(
        self,
        *,
        from_workspace: str | None,
        defaults: PromotionSettingsDefaults,
    ) -> PromoteDeploymentAiResult:
        """Run atomic promotion; raise PromoteDeploymentAiError on failure."""
        ...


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
