"""Spike-local prompt repository for #734 Config A impact identification."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping

from contracts.cases import ALLOWED_IMPACT_KINDS, CORE_DIMENSIONS
from domain.models import PromptVariant
from domain.ports import PromptRepository

IMPACT_PROMPT_KEY = "spike734_impact_identification"

_KINDS = ", ".join(sorted(ALLOWED_IMPACT_KINDS))
_DIMS = ", ".join(sorted(CORE_DIMENSIONS))

_IMPACT_SYSTEM = (
    "You identify planning-time change impacts for evaluation only. "
    "Return JSON with keys: impacts, abstained_dimensions, "
    "unsupported_dimensions, no_impact, product_gaps. "
    f"Each impact needs kind (one of: {_KINDS}), target_id, and "
    "evidence_refs (list of artifact ids present in the provided context). "
    f"Dimension lists must use only: {_DIMS}. "
    "Cite only evidence present in the provided context. "
    "If a value is invalid or unsupported, abstain on that dimension via "
    "abstained_dimensions rather than inventing kinds or citations. "
    "Do not invent ground truth or post-cutoff outcomes."
)


def impact_prompt_content_hash() -> str:
    """SHA-256 of the Config A impact system prompt (pin integrity)."""
    return hashlib.sha256(_IMPACT_SYSTEM.encode("utf-8")).hexdigest()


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
