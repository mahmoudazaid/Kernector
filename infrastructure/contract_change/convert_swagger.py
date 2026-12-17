"""Offline Swagger 2.0 → OpenAPI conversion via pinned spec2openapi (#736)."""

from __future__ import annotations

import re
from typing import Any

import spec2openapi
from spec2openapi import ConversionError

_HTTP_METHODS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)

# Only these fixed operationId templates are restored/ignored. Matching any
# substring "operationId" would let path/definition names bypass fail-closed.
_OPERATION_ID_ASSUMPTION = re.compile(
    r": (no operationId; generated '[^']*'"
    r"|operationId '.*' normalized to '[^']*' \(FastMCP tool-name convention\)"
    r"|operationId '.*' already used; renamed to '[^']*')$"
)


class SwaggerConversionError(Exception):
    """Conversion refused or failed."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


def convert_swagger2(document: dict[str, Any], *, target_version: str) -> dict[str, Any]:
    """Convert a Swagger 2.0 mapping to OpenAPI 3.x offline.

    Never loads remote URLs. Non-empty ``x-s2o.lossy`` is a hard failure.
    Source ``operationId`` values are restored after conversion so FastMCP
    rewrites / generated ids cannot silently diverge equivalent contracts.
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

    cleaned = {key: value for key, value in converted.items() if key != "x-s2o"}
    _restore_operation_ids(document, cleaned)
    remaining = _non_operation_id_assumptions(assumptions)
    if remaining:
        raise SwaggerConversionError(
            "normalization_loss",
            "converter assumptions refused: " + "; ".join(remaining),
        )
    cleaned["__s2o_assumptions__"] = ()
    return cleaned


def _restore_operation_ids(source: dict[str, Any], converted: dict[str, Any]) -> None:
    src_paths = source.get("paths")
    out_paths = converted.get("paths")
    if not isinstance(src_paths, dict) or not isinstance(out_paths, dict):
        return
    for path, item in src_paths.items():
        if not isinstance(item, dict):
            continue
        out_item = out_paths.get(path)
        if not isinstance(out_item, dict):
            continue
        for method, op in item.items():
            if method not in _HTTP_METHODS or not isinstance(op, dict):
                continue
            out_op = out_item.get(method)
            if not isinstance(out_op, dict):
                continue
            if "operationId" in op:
                out_op["operationId"] = op["operationId"]
            else:
                out_op.pop("operationId", None)


def _non_operation_id_assumptions(assumptions: list[Any]) -> list[str]:
    remaining: list[str] = []
    for item in assumptions:
        text = str(item)
        if _OPERATION_ID_ASSUMPTION.search(text):
            continue
        remaining.append(text)
    return remaining
