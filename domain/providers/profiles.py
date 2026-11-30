"""Workspace AI purpose profile models and validation (#463)."""

from __future__ import annotations

import json
import math
import re
import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Mapping

from domain.errors import UnknownProviderError
from domain.providers.capabilities import (
    Purpose,
    capabilities_for,
    known_providers,
)
from domain.providers.errors import ProfileError, ProfileValidationError

ProfileSource = Literal["sql", "env"]

_PURPOSES: frozenset[str] = frozenset({"chat", "rewrite", "embedding", "judge"})
_CREDENTIALLESS_PROVIDERS: frozenset[str] = frozenset({"ollama"})
_MAX_ID_LEN = 128
_MAX_MODEL_ID_LEN = 512
_MAX_PARAMETERS_JSON_BYTES = 4096
_MAX_PARAMETER_DEPTH = 1
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_LOCAL_OLLAMA_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class ProfileStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


def new_profile_id() -> str:
    """Return a fresh opaque profile id."""
    return f"prof_{uuid.uuid4().hex}"


def is_credentialless_provider(provider: str) -> bool:
    """Return whether *provider* may activate without a vault credential."""
    return provider.strip().lower() in _CREDENTIALLESS_PROVIDERS


def validate_purpose(raw: str) -> Purpose:
    """Normalize and validate a purpose id."""
    value = _require_token(raw, field="purpose", max_len=32)
    if value not in _PURPOSES:
        raise ProfileValidationError("purpose is not supported")
    return value  # type: ignore[return-value]


def validate_provider(raw: str) -> str:
    """Normalize and validate a registered provider id."""
    value = _require_token(raw, field="provider", max_len=64).lower()
    if value not in known_providers():
        raise ProfileValidationError("provider is not supported")
    return value


def validate_model_id(raw: str) -> str:
    """Normalize and validate a model id."""
    return _require_token(raw, field="model_id", max_len=_MAX_MODEL_ID_LEN)


def validate_profile_id(raw: str) -> str:
    """Normalize and validate a profile id."""
    return _require_token(raw, field="profile_id", max_len=_MAX_ID_LEN)


def validate_credential_id(raw: str) -> str:
    """Normalize and validate a credential id."""
    return _require_token(raw, field="credential_id", max_len=_MAX_ID_LEN)


def validate_base_url(provider: str, raw: str | None) -> str | None:
    """Validate *raw* when the provider advertises custom_base_url.

    Absolute URL required. No userinfo, query, or fragment. HTTPS required
    except loopback Ollama plain-HTTP development URLs.
    """
    known = validate_provider(provider)
    try:
        caps = capabilities_for(known)
    except UnknownProviderError as error:
        raise ProfileValidationError("provider is not supported") from error
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if caps.custom_base_url and is_credentialless_provider(known):
            raise ProfileValidationError("base_url is required")
        return None
    if not caps.custom_base_url:
        raise ProfileValidationError("base_url is not supported for provider")
    if not isinstance(raw, str):
        raise ProfileValidationError("base_url is invalid")
    value = raw.strip()
    if _CONTROL_CHARS.search(value) or len(value) > 2048:
        raise ProfileValidationError("base_url is invalid")
    scheme, host = _split_absolute_http_url(value)
    if scheme == "http":
        if not (known == "ollama" and host in _LOCAL_OLLAMA_HOSTS):
            raise ProfileValidationError("base_url must use https")
    return value


def _split_absolute_http_url(value: str) -> tuple[str, str]:
    """Return ``(scheme, host)`` for an absolute http(s) URL without urllib."""
    if "://" not in value:
        raise ProfileValidationError("base_url must be an absolute http(s) URL")
    scheme, remainder = value.split("://", 1)
    scheme = scheme.lower()
    if scheme not in {"http", "https"} or not remainder:
        raise ProfileValidationError("base_url must be an absolute http(s) URL")
    if "?" in remainder or "#" in remainder:
        raise ProfileValidationError("base_url must not include query or fragment")
    authority = remainder.split("/", 1)[0]
    if not authority:
        raise ProfileValidationError("base_url must be an absolute http(s) URL")
    if "@" in authority:
        raise ProfileValidationError("base_url must not embed credentials")
    if authority.startswith("["):
        end = authority.find("]")
        if end < 0:
            raise ProfileValidationError("base_url must be an absolute http(s) URL")
        host = authority[1:end].lower()
    elif ":" in authority:
        host = authority.rsplit(":", 1)[0].lower()
    else:
        host = authority.lower()
    if not host:
        raise ProfileValidationError("base_url must be an absolute http(s) URL")
    return scheme, host


def validate_parameters(
    provider: str, parameters: Mapping[str, object] | None
) -> dict[str, object]:
    """Validate parameter names/types against provider capabilities."""
    known = validate_provider(provider)
    if parameters is None:
        return {}
    if not isinstance(parameters, Mapping):
        raise ProfileError("parameters must be a mapping")
    try:
        allowed = capabilities_for(known).parameters
    except UnknownProviderError as error:
        raise ProfileValidationError("provider is not supported") from error
    out: dict[str, object] = {}
    for key, value in parameters.items():
        if not isinstance(key, str) or not key or _CONTROL_CHARS.search(key):
            raise ProfileValidationError("parameter name is invalid")
        if key not in allowed:
            raise ProfileValidationError("unknown parameter")
        out[key] = _validate_parameter_value(key, value)
    encoded = canonical_parameters_json(out)
    if len(encoded.encode("utf-8")) > _MAX_PARAMETERS_JSON_BYTES:
        raise ProfileValidationError("parameters exceed size limit")
    return dict(sorted(out.items()))


def canonical_parameters_json(parameters: Mapping[str, object]) -> str:
    """Return sorted, compact JSON for persistence."""
    return json.dumps(dict(sorted(parameters.items())), separators=(",", ":"), sort_keys=True)


@dataclass(frozen=True, slots=True)
class WorkspaceAiProfile:
    """Non-secret purpose profile — never carries plaintext or ciphertext."""

    profile_id: str
    workspace_id: str
    purpose: Purpose
    provider: str
    model_id: str
    base_url: str | None
    credential_id: str | None
    parameters: dict[str, object]
    status: ProfileStatus
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class ResolvedAiProfile:
    """Sanitized effective configuration for a purpose (no secrets)."""

    purpose: Purpose
    provider: str
    model_id: str
    base_url: str | None
    credential_id: str | None
    parameters: dict[str, object]
    source: ProfileSource


def _require_token(raw: object, *, field: str, max_len: int) -> str:
    if not isinstance(raw, str):
        raise ProfileValidationError(f"{field} is invalid")
    value = raw.strip()
    if not value:
        raise ProfileValidationError(f"{field} is required")
    if len(value) > max_len or _CONTROL_CHARS.search(value):
        raise ProfileValidationError(f"{field} is invalid")
    return value


def _validate_parameter_value(name: str, value: object) -> object:
    if isinstance(value, Mapping) or isinstance(value, (list, tuple)):
        raise ProfileValidationError("parameters exceed depth limit")
    if name == "temperature":
        number = _require_finite_number(value)
        if not 0.0 <= number <= 2.0:
            raise ProfileValidationError("temperature out of range")
        return number
    if name == "top_p":
        number = _require_finite_number(value)
        if not 0.0 <= number <= 1.0:
            raise ProfileValidationError("top_p out of range")
        return number
    if name == "max_tokens":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ProfileValidationError("max_tokens must be an integer")
        if value < 1 or value > 1_000_000:
            raise ProfileValidationError("max_tokens out of range")
        return value
    raise ProfileValidationError("unknown parameter")


def _require_finite_number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProfileValidationError("parameter must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ProfileValidationError("parameter must be finite")
    return number


# Depth constant reserved for nested checks if parameters grow.
assert _MAX_PARAMETER_DEPTH == 1
