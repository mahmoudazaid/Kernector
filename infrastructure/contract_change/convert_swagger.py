"""Offline Swagger 2.0 → OpenAPI conversion via pinned spec2openapi (#736)."""

from __future__ import annotations

from typing import Any

import spec2openapi
from spec2openapi import ConversionError


class SwaggerConversionError(Exception):
    """Conversion refused or failed."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


def convert_swagger2(document: dict[str, Any], *, target_version: str) -> dict[str, Any]:
    """Convert a Swagger 2.0 mapping to OpenAPI 3.x offline.

    Never loads remote URLs. Non-empty ``x-s2o.lossy`` is a hard failure.
    """
    try:
        converted = spec2openapi.convert_swagger(
            document, openapi_version=target_version, strict=False
        )
    except ConversionError as exc:
        raise SwaggerConversionError("conversion_failed", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — map unexpected converter errors
        raise SwaggerConversionError("conversion_failed", str(exc)) from exc

    report = converted.get("x-s2o") if isinstance(converted, dict) else None
    lossy = []
    assumptions = []
    if isinstance(report, dict):
        lossy = list(report.get("lossy") or [])
        assumptions = list(report.get("assumptions") or [])
    if lossy:
        raise SwaggerConversionError(
            "normalization_loss",
            "lossy conversion: " + "; ".join(str(item) for item in lossy),
        )
    # Drop converter report from the validated document; keep assumptions
    # for the caller via a side channel on the dict under a private key.
    cleaned = {key: value for key, value in converted.items() if key != "x-s2o"}
    cleaned["__s2o_assumptions__"] = tuple(str(item) for item in assumptions)
    return cleaned
