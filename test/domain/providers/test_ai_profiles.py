"""Domain contracts for workspace AI purpose profiles (#463)."""

from __future__ import annotations

import math
from dataclasses import asdict

import pytest

from domain.providers.errors import ProfileError, ProfileValidationError
from domain.providers.profiles import (
    ProfileStatus,
    ResolvedAiProfile,
    WorkspaceAiProfile,
    canonical_parameters_json,
    is_credentialless_provider,
    new_profile_id,
    validate_base_url,
    validate_credential_id,
    validate_model_id,
    validate_parameters,
    validate_profile_id,
    validate_provider,
    validate_purpose,
)


def test_new_profile_id_is_opaque_prefixed() -> None:
    profile_id = new_profile_id()
    assert profile_id.startswith("prof_")
    assert len(profile_id) > len("prof_")
    assert new_profile_id() != profile_id


def test_only_ollama_is_credentialless() -> None:
    assert is_credentialless_provider("ollama") is True
    for provider in ("openrouter", "openai", "anthropic", "gemini"):
        assert is_credentialless_provider(provider) is False


def test_workspace_ai_profile_allows_optional_credential_id() -> None:
    profile = WorkspaceAiProfile(
        profile_id="prof_1",
        workspace_id="ws-a",
        purpose="chat",
        provider="ollama",
        model_id="llama3",
        base_url="http://127.0.0.1:11434",
        credential_id=None,
        parameters={},
        status=ProfileStatus.ACTIVE,
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
    )
    assert profile.credential_id is None
    assert not hasattr(profile, "plaintext_secret")
    assert not hasattr(profile, "encrypted_secret")


def test_resolved_ai_profile_is_sanitized_and_sourced() -> None:
    resolved = ResolvedAiProfile(
        purpose="embedding",
        provider="openai",
        model_id="text-embedding-3-small",
        base_url=None,
        credential_id="cred_2",
        parameters={},
        source="sql",
    )
    assert resolved.source == "sql"
    assert resolved.credential_id == "cred_2"
    dumped = asdict(resolved)
    text = repr(resolved) + str(dumped)
    for forbidden in (
        "api_key",
        "plaintext_secret",
        "encrypted_secret",
        "ciphertext",
        "nonce",
        "key_hint",
    ):
        assert forbidden not in dumped
        assert forbidden not in text


def test_env_resolved_profile_has_null_credential_id() -> None:
    resolved = ResolvedAiProfile(
        purpose="chat",
        provider="openrouter",
        model_id="openrouter/auto",
        base_url=None,
        credential_id=None,
        parameters={},
        source="env",
    )
    assert resolved.credential_id is None
    assert resolved.source == "env"


def test_validate_purpose_and_provider() -> None:
    assert validate_purpose("chat") == "chat"
    assert validate_provider("OpenRouter") == "openrouter"
    with pytest.raises(ProfileValidationError):
        validate_purpose("  ")
    with pytest.raises(ProfileValidationError):
        validate_purpose("summarize")  # type: ignore[arg-type]
    with pytest.raises(ProfileValidationError):
        validate_provider("unknown-vendor")


def test_validate_ids_reject_blank_control_and_long() -> None:
    assert validate_model_id("gpt-4o") == "gpt-4o"
    assert validate_profile_id("prof_abc") == "prof_abc"
    assert validate_credential_id("cred_1") == "cred_1"
    with pytest.raises(ProfileValidationError):
        validate_model_id(" ")
    with pytest.raises(ProfileValidationError):
        validate_model_id("bad\nid")
    with pytest.raises(ProfileValidationError):
        validate_model_id("x" * 513)
    with pytest.raises(ProfileValidationError):
        validate_credential_id("cred\x00")


def test_validate_base_url_only_when_custom_supported() -> None:
    assert validate_base_url("openrouter", "https://openrouter.ai/api/v1") == (
        "https://openrouter.ai/api/v1"
    )
    assert validate_base_url("ollama", "http://127.0.0.1:11434") == (
        "http://127.0.0.1:11434"
    )
    assert validate_base_url("openai", None) is None
    with pytest.raises(ProfileValidationError, match="base_url"):
        validate_base_url("openai", "https://example.com")
    with pytest.raises(ProfileValidationError):
        validate_base_url("ollama", "https://user:pass@example.com/v1")
    with pytest.raises(ProfileValidationError):
        validate_base_url("ollama", "https://example.com/v1?x=1")
    with pytest.raises(ProfileValidationError):
        validate_base_url("ollama", "https://example.com/v1#frag")
    with pytest.raises(ProfileValidationError):
        validate_base_url("ollama", "http://example.com:11434")


def test_validate_parameters_allowlist_types_and_canonical_json() -> None:
    params = validate_parameters(
        "openrouter",
        {"temperature": 0.2, "max_tokens": 100, "top_p": 0.9},
    )
    assert params == {"max_tokens": 100, "temperature": 0.2, "top_p": 0.9}
    assert canonical_parameters_json(params) == (
        '{"max_tokens":100,"temperature":0.2,"top_p":0.9}'
    )
    with pytest.raises(ProfileValidationError, match="unknown"):
        validate_parameters("openrouter", {"api_key": "sk-secret"})
    with pytest.raises(ProfileValidationError):
        validate_parameters("openrouter", {"temperature": math.nan})
    with pytest.raises(ProfileValidationError):
        validate_parameters("openrouter", {"max_tokens": -1})
    with pytest.raises(ProfileValidationError, match="depth"):
        validate_parameters("openrouter", {"temperature": {"a": 1}})  # type: ignore[dict-item]
    with pytest.raises(ProfileError):
        validate_parameters("openrouter", "nope")  # type: ignore[arg-type]
