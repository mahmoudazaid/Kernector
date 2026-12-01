"""Connection URL safety for automatic AI provider detection."""

from __future__ import annotations

import pytest

from domain.providers.connection_url import (
    ConnectionUrlError,
    is_forbidden_metadata_host,
    normalize_connection_url,
    origins_match,
    validate_redirect_target,
)


def test_normalize_connection_url_strips_and_rejects_unsafe_shapes() -> None:
    assert (
        normalize_connection_url("  https://openrouter.ai/api/v1  ")
        == "https://openrouter.ai/api/v1"
    )
    assert (
        normalize_connection_url("http://localhost:11434")
        == "http://localhost:11434"
    )
    assert (
        normalize_connection_url("http://127.0.0.1:11434/")
        == "http://127.0.0.1:11434/"
    )

    with pytest.raises(ConnectionUrlError, match="absolute"):
        normalize_connection_url("openrouter.ai/api/v1")
    with pytest.raises(ConnectionUrlError, match="https|http"):
        normalize_connection_url("ftp://example.com/v1")
    with pytest.raises(ConnectionUrlError, match="credentials"):
        normalize_connection_url("https://user:pass@openrouter.ai/api/v1")
    with pytest.raises(ConnectionUrlError, match="query|fragment"):
        normalize_connection_url("https://openrouter.ai/api/v1?x=1")
    with pytest.raises(ConnectionUrlError, match="query|fragment"):
        normalize_connection_url("https://openrouter.ai/api/v1#frag")
    with pytest.raises(ConnectionUrlError, match="https"):
        normalize_connection_url("http://example.com:11434")


def test_normalize_blocks_cloud_metadata_endpoints() -> None:
    with pytest.raises(ConnectionUrlError, match="Unsupported|invalid|metadata"):
        normalize_connection_url("http://169.254.169.254/latest/meta-data")
    with pytest.raises(ConnectionUrlError, match="Unsupported|invalid|metadata"):
        normalize_connection_url("https://metadata.google.internal/computeMetadata/v1")
    assert is_forbidden_metadata_host("169.254.169.254")
    assert is_forbidden_metadata_host("metadata.google.internal")


def test_redirect_target_must_match_validated_origin() -> None:
    origin = "https://openrouter.ai/api/v1"
    assert (
        validate_redirect_target(origin, "https://openrouter.ai/api/v1/models")
        == "https://openrouter.ai/api/v1/models"
    )
    with pytest.raises(ConnectionUrlError, match="redirect|origin"):
        validate_redirect_target(origin, "https://evil.example/steal")
    with pytest.raises(ConnectionUrlError, match="redirect|origin|metadata"):
        validate_redirect_target(origin, "http://169.254.169.254/")
    assert origins_match(
        "https://openrouter.ai/api/v1",
        "https://openrouter.ai/api/v1/models",
    )
    assert not origins_match(
        "https://openrouter.ai/api/v1",
        "https://evil.example/api/v1",
    )
