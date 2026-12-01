"""Domain invariants for System AI provider registry (#527)."""

from __future__ import annotations

import pytest

from domain.providers.system_ai_providers import normalize_model_id, via_label_for


def test_openrouter_vendor_prefixed_model_stays_via_openrouter() -> None:
    assert via_label_for("openrouter") == "via OpenRouter"
    assert normalize_model_id("openai/gpt-4o-mini") == "openai/gpt-4o-mini"
    assert normalize_model_id("  anthropic/claude-sonnet-4.5  ") == (
        "anthropic/claude-sonnet-4.5"
    )


def test_normalize_model_id_rejects_empty() -> None:
    with pytest.raises(ValueError, match="model_id is required"):
        normalize_model_id("")
    with pytest.raises(ValueError, match="model_id is required"):
        normalize_model_id("   ")
