"""Canonical embedding identity for #380 processing fingerprints (#464)."""

from __future__ import annotations

from domain.knowledge import ProcessingProfile, fingerprint_embedding_model
from domain.providers.profiles import ResolvedAiProfile
from application.chunking import CHUNKER_VERSION
from application.providers.embedding_identity import (
    canonical_embedding_identity,
    equivalent_embedding_model_identities,
    equivalent_processing_fingerprints,
    processing_embedding_model_field,
)


def _embedding(**overrides: object) -> ResolvedAiProfile:
    payload: dict[str, object] = {
        "purpose": "embedding",
        "provider": "openrouter",
        "model_id": "qwen/qwen3-embedding-8b",
        "base_url": "https://openrouter.ai/api/v1",
        "credential_id": "cred_1",
        "parameters": {},
        "source": "sql",
    }
    payload.update(overrides)
    return ResolvedAiProfile(**payload)  # type: ignore[arg-type]


def test_canonical_identity_includes_provider_model_base_url_params() -> None:
    identity = canonical_embedding_identity(
        _embedding(
            base_url="https://custom.openrouter.proxy/v1",
            parameters={"temperature": 0.0},
        )
    )
    assert '"provider":"openrouter"' in identity
    assert '"model_id":"qwen/qwen3-embedding-8b"' in identity
    assert '"base_url":"https://custom.openrouter.proxy/v1"' in identity
    assert "cred_1" not in identity
    assert "secret" not in identity.lower()


def test_sql_default_openrouter_base_url_stays_main_compatible() -> None:
    """SQL cards with the published default must keep main's identity bytes."""
    identity = canonical_embedding_identity(_embedding())
    assert identity == (
        '{"base_url":"https://openrouter.ai/api/v1",'
        '"model_id":"qwen/qwen3-embedding-8b",'
        '"parameters":{},'
        '"provider":"openrouter"}'
    )
    assert fingerprint_embedding_model(identity) == (
        "79b09b2032d794939f4b64b2ffed55bd3ebf7e5a37c1bd665bb6df602828a711"
    )


def test_unset_and_default_base_url_are_equivalent_not_rewritten() -> None:
    unset = canonical_embedding_identity(_embedding(base_url=None))
    default = canonical_embedding_identity(
        _embedding(base_url="https://openrouter.ai/api/v1")
    )
    assert unset != default
    assert '"base_url":null' in unset
    assert '"base_url":"https://openrouter.ai/api/v1"' in default
    assert unset in equivalent_embedding_model_identities(default)
    assert default in equivalent_embedding_model_identities(unset)


def test_custom_openrouter_base_url_is_not_equivalent_to_default() -> None:
    default = canonical_embedding_identity(
        _embedding(base_url="https://openrouter.ai/api/v1")
    )
    custom = canonical_embedding_identity(
        _embedding(base_url="https://custom.openrouter.proxy/v1")
    )
    assert default != custom
    assert custom not in equivalent_embedding_model_identities(default)


def test_equivalent_processing_fingerprints_bridge_null_and_default() -> None:
    unset_profile = ProcessingProfile(
        chunker_version=CHUNKER_VERSION,
        chunk_size=800,
        chunk_overlap=100,
        embedding_model=canonical_embedding_identity(_embedding(base_url=None)),
    )
    default_profile = ProcessingProfile(
        chunker_version=CHUNKER_VERSION,
        chunk_size=800,
        chunk_overlap=100,
        embedding_model=canonical_embedding_identity(_embedding()),
    )
    assert unset_profile.fingerprint != default_profile.fingerprint
    assert unset_profile.fingerprint in equivalent_processing_fingerprints(
        default_profile
    )
    assert default_profile.fingerprint in equivalent_processing_fingerprints(
        unset_profile
    )


def test_credential_rotation_does_not_change_identity() -> None:
    a = canonical_embedding_identity(_embedding(credential_id="cred_old"))
    b = canonical_embedding_identity(_embedding(credential_id="cred_new"))
    assert a == b


def test_model_change_changes_identity() -> None:
    a = canonical_embedding_identity(_embedding())
    b = canonical_embedding_identity(
        _embedding(model_id="openai/text-embedding-3-small")
    )
    assert a != b


def test_processing_field_always_includes_provider_and_model() -> None:
    field = processing_embedding_model_field(_embedding())
    assert field == canonical_embedding_identity(_embedding())
    assert '"provider":"openrouter"' in field
    assert '"model_id":"qwen/qwen3-embedding-8b"' in field


def test_provider_change_with_same_model_id_changes_processing_field() -> None:
    openrouter = processing_embedding_model_field(
        _embedding(provider="openrouter", model_id="text-embedding-3-small")
    )
    openai = processing_embedding_model_field(
        _embedding(
            provider="openai",
            model_id="text-embedding-3-small",
            base_url="https://api.openai.com/v1",
        )
    )
    assert openrouter != openai


def test_processing_field_includes_params_in_canonical_identity() -> None:
    field = processing_embedding_model_field(
        _embedding(parameters={"dimensions": 1024})
    )
    assert field == canonical_embedding_identity(
        _embedding(parameters={"dimensions": 1024})
    )
    assert field != "qwen/qwen3-embedding-8b"
