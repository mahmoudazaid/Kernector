"""Values exchanged by the deployment AI promotion seam (#520)."""

from __future__ import annotations

from dataclasses import dataclass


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
