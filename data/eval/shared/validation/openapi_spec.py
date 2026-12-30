"""Version-aware OpenAPI validation, separate from YAML parsing.

YAML parsing only checks document structure. OpenAPI compliance uses
``openapi_spec_validator``, which selects the validator for the declared
OpenAPI or Swagger version. Invalid specifications stay validation-negative
cases and are not repaired here.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from openapi_spec_validator import validate
from openapi_spec_validator.exceptions import OpenAPISpecValidatorError


VALIDATOR_NAME = "openapi_spec_validator"


@dataclass(frozen=True)
class YamlParseResult:
    """Result of YAML parsing without OpenAPI compliance checks."""

    yaml_parsed: bool
    document: dict[str, Any] | None
    openapi_version: str | None
    error: str


@dataclass(frozen=True)
class OpenApiComplianceResult:
    """Result of version-aware OpenAPI compliance validation."""

    openapi_valid: bool
    openapi_version: str | None
    validator_name: str
    error: str


@dataclass(frozen=True)
class OpenApiFileResult:
    """Combined parse and compliance result for one specification file."""

    path: str
    sha256: str
    yaml_parsed: bool
    openapi_valid: bool
    openapi_version: str | None
    validator_name: str
    error: str
    independent_valid: bool
    independent_error: str
    role: str


def _declared_version(document: dict[str, Any]) -> str | None:
    version = document.get("openapi") or document.get("swagger")
    if version is None:
        return None
    return str(version)


def parse_openapi_yaml(raw: bytes) -> YamlParseResult:
    """Parse specification bytes as YAML without OpenAPI compliance checks.

    Args:
        raw (bytes): Specification file bytes.

    Returns:
        YamlParseResult: Parse outcome and declared version when present.
    """
    try:
        document = yaml.safe_load(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return YamlParseResult(
            yaml_parsed=False,
            document=None,
            openapi_version=None,
            error=str(exc).splitlines()[0][:200],
        )
    if not isinstance(document, dict):
        return YamlParseResult(
            yaml_parsed=False,
            document=None,
            openapi_version=None,
            error="root is not an object",
        )
    return YamlParseResult(
        yaml_parsed=True,
        document=document,
        openapi_version=_declared_version(document),
        error="",
    )


def validate_openapi_document(document: dict[str, Any]) -> OpenApiComplianceResult:
    """Validate a parsed document against the declared OpenAPI version.

    Args:
        document (dict[str, Any]): Parsed specification object.

    Returns:
        OpenApiComplianceResult: Compliance outcome from the version-aware validator.
    """
    version = _declared_version(document)
    try:
        validate(document)
    except OpenAPISpecValidatorError as exc:
        message = str(exc).splitlines()[0][:200]
        return OpenApiComplianceResult(
            openapi_valid=False,
            openapi_version=version,
            validator_name=VALIDATOR_NAME,
            error=message,
        )
    except Exception as exc:  # noqa: BLE001
        message = str(exc).splitlines()[0][:200]
        return OpenApiComplianceResult(
            openapi_valid=False,
            openapi_version=version,
            validator_name=VALIDATOR_NAME,
            error=message,
        )
    return OpenApiComplianceResult(
        openapi_valid=True,
        openapi_version=version,
        validator_name=VALIDATOR_NAME,
        error="",
    )


def validate_openapi_file(path: Path) -> OpenApiFileResult:
    """Parse then independently validate one specification file.

    Args:
        path (Path): Specification path.

    Returns:
        OpenApiFileResult: Hash, parse, and compliance results.
    """
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    parsed = parse_openapi_yaml(raw)
    if not parsed.yaml_parsed or parsed.document is None:
        return OpenApiFileResult(
            path=path.name,
            sha256=digest,
            yaml_parsed=False,
            openapi_valid=False,
            openapi_version=parsed.openapi_version,
            validator_name=VALIDATOR_NAME,
            error=parsed.error,
            independent_valid=False,
            independent_error=parsed.error,
            role="validation_negative",
        )
    compliance = validate_openapi_document(parsed.document)
    error = compliance.error
    if error and not error.startswith("OpenAPIValidationError:"):
        recorded = f"OpenAPIValidationError: {error}"
    else:
        recorded = error
    valid = compliance.openapi_valid
    return OpenApiFileResult(
        path=path.name,
        sha256=digest,
        yaml_parsed=True,
        openapi_valid=valid,
        openapi_version=compliance.openapi_version or parsed.openapi_version,
        validator_name=VALIDATOR_NAME,
        error=recorded,
        independent_valid=valid,
        independent_error=recorded,
        role="historically_valid" if valid else "validation_negative",
    )
