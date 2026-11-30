"""Deployment general System AI configuration models (#520)."""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SystemAiConfiguration:
    """Non-secret deployment AI configuration — never carries plaintext secrets."""

    primary_provider: str
    provider_base_url: str | None
    credential_id: str | None
    default_chat_model: str
    allowed_chat_models: tuple[str, ...]
    embedding_model: str
    provider_timeout: float
    ollama_base_url: str | None
    ollama_default_model: str | None
    ollama_timeout: float | None
    ollama_probe_timeout: float | None
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class SystemAiConfigurationView:
    """Read view with safe credential hint resolved from the credential store."""

    configuration: SystemAiConfiguration
    credential_key_hint: str | None


def canonical_allowed_chat_models_json(models: tuple[str, ...] | list[str]) -> str:
    """Return sorted-stable, compact JSON for allowed chat models persistence."""
    values = [str(item).strip() for item in models if str(item).strip()]
    return json.dumps(values, separators=(",", ":"), ensure_ascii=False)


def parse_allowed_chat_models_json(raw: str) -> tuple[str, ...]:
    """Parse persisted allowed chat models JSON into a tuple of model ids."""
    parsed = json.loads(raw)
    if not isinstance(parsed, list):
        raise ValueError("allowed_chat_models must be a JSON array")
    out: list[str] = []
    for item in parsed:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("allowed_chat_models entries must be non-blank strings")
        out.append(item.strip())
    return tuple(out)
