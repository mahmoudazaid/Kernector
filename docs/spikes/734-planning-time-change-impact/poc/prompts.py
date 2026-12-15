"""Spike-local prompt repository for #734 Config A impact identification."""

from __future__ import annotations

from collections.abc import Mapping

from domain.models import PromptVariant
from domain.ports import PromptRepository

IMPACT_PROMPT_KEY = "spike734_impact_identification"

_IMPACT_SYSTEM = (
    "You identify planning-time change impacts for evaluation only. "
    "Return JSON with keys: impacts, abstained_dimensions, "
    "unsupported_dimensions, no_impact, product_gaps. "
    "Each impact needs kind, target_id, and evidence_refs. "
    "Cite only evidence present in the provided context. "
    "Do not invent ground truth or post-cutoff outcomes."
)


class Spike734PromptRepository:
    """In-memory PromptRepository exposing the Config A impact prompt."""

    def __init__(self) -> None:
        self._variants: dict[str, PromptVariant] = {
            IMPACT_PROMPT_KEY: PromptVariant(
                key=IMPACT_PROMPT_KEY,
                name="Spike 734 impact identification",
                description=(
                    "Structured planning-time impact identification for "
                    "Config A evaluation harness"
                ),
                system=_IMPACT_SYSTEM,
            )
        }

    def all(self) -> Mapping[str, PromptVariant]:
        return dict(self._variants)

    def default_key(self) -> str | None:
        return IMPACT_PROMPT_KEY


def build_spike734_prompt_repository() -> PromptRepository:
    """Factory for wiring into ``build_ask_knowledge(prompt_repository=...)``."""
    return Spike734PromptRepository()
