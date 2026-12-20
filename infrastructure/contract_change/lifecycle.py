"""Prepare engine input copies that restore lifecycle-silenced findings.

oasdiff hides findings on ``draft``/``alpha`` operations and on deprecated
elements removed after ``x-sunset``. Opaque and coverage detectors still
read the original normalized bytes. The compare path runs the engine on
those originals, then, when either document uses lifecycle fields, on
copies with silencing fields removed.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

from infrastructure.contract_change.opaque import load_document

_DEFAULT_31_DIALECT = "https://spec.openapis.org/oas/3.1/dialect/base"
_MAP_KEYS = frozenset(
    {
        "properties",
        "patternProperties",
        "dependentSchemas",
        "$defs",
        "definitions",
        "headers",
        "content",
        "schemas",
        "parameters",
        "responses",
        "pathItems",
        "requestBodies",
        "callbacks",
        "examples",
        "links",
        "encoding",
        "paths",
        "webhooks",
    }
)


def documents_use_lifecycle_fields(baseline_raw: bytes, candidate_raw: bytes) -> bool:
    """Return whether either document contains lifecycle silencing fields.

    Args:
        baseline_raw (bytes): Baseline normalized bytes.
        candidate_raw (bytes): Candidate normalized bytes.

    Returns:
        bool: True when a stability or sunset field is present, or either
        document cannot be parsed.
    """
    for raw in (baseline_raw, candidate_raw):
        try:
            document = load_document(raw)
        except (UnicodeDecodeError, ValueError):
            return True
        if _contains_lifecycle(document):
            return True
    return False


def strip_lifecycle_fields(raw: bytes) -> bytes:
    """Return a copy with silencing stability and expired sunset fields removed.

    Args:
        raw (bytes): Normalized document bytes.

    Returns:
        bytes: Engine-only copy. The original bytes are returned when the
        document cannot be parsed.
    """
    try:
        document = load_document(raw)
    except (UnicodeDecodeError, ValueError):
        return raw
    if not isinstance(document, dict):
        return raw
    copied = json.loads(json.dumps(document))
    _strip_lifecycle(copied)
    return _dump(copied)


def schema_contract_differs(baseline_raw: bytes, candidate_raw: bytes) -> bool:
    """Return whether OpenAPI major/minor version or JSON Schema dialect changed.

    Patch releases do not change keyword meaning. An omitted OpenAPI 3.1
    dialect is treated as the default base dialect.

    Args:
        baseline_raw (bytes): Baseline normalized bytes.
        candidate_raw (bytes): Candidate normalized bytes.

    Returns:
        bool: True when major/minor version or dialect differ, or either
        document cannot be parsed.
    """
    try:
        baseline = load_document(baseline_raw)
        candidate = load_document(candidate_raw)
    except (UnicodeDecodeError, ValueError):
        return True
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        return True
    return (
        _major_minor(baseline.get("openapi")) != _major_minor(candidate.get("openapi"))
        or baseline.get("swagger") != candidate.get("swagger")
        or _effective_dialect(baseline) != _effective_dialect(candidate)
    )


def _dump(document: dict) -> bytes:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _major_minor(version: object) -> object:
    if not isinstance(version, str):
        return version
    parts = version.strip().split(".")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return (parts[0], parts[1])
    return version


def _effective_dialect(document: dict) -> object:
    dialect = document.get("jsonSchemaDialect")
    openapi = document.get("openapi")
    if dialect is None and isinstance(openapi, str) and openapi.startswith("3.1"):
        return _DEFAULT_31_DIALECT
    return dialect


def _contains_lifecycle(node: object) -> bool:
    stack: list[tuple[object, bool]] = [(node, False)]
    seen: set[int] = set()
    while stack:
        current, in_map = stack.pop()
        if isinstance(current, dict):
            marker = id(current)
            if marker in seen:
                continue
            seen.add(marker)
            if in_map:
                for value in current.values():
                    stack.append((value, False))
                continue
            if _object_has_lifecycle(current):
                return True
            for key, value in current.items():
                stack.append((value, key in _MAP_KEYS))
        elif isinstance(current, list):
            marker = id(current)
            if marker in seen:
                continue
            seen.add(marker)
            for value in current:
                stack.append((value, False))
    return False


def _strip_lifecycle(node: object) -> None:
    stack: list[tuple[object, bool]] = [(node, False)]
    seen: set[int] = set()
    while stack:
        current, in_map = stack.pop()
        if isinstance(current, dict):
            marker = id(current)
            if marker in seen:
                continue
            seen.add(marker)
            if in_map:
                for value in current.values():
                    stack.append((value, False))
                continue
            _strip_object_lifecycle(current)
            for key, value in current.items():
                stack.append((value, key in _MAP_KEYS))
        elif isinstance(current, list):
            marker = id(current)
            if marker in seen:
                continue
            seen.add(marker)
            for value in current:
                stack.append((value, False))


def _object_has_lifecycle(node: dict) -> bool:
    if isinstance(node.get("x-stability-level"), str):
        return True
    return node.get("x-sunset") is not None


def _strip_object_lifecycle(node: dict) -> None:
    if isinstance(node.get("x-stability-level"), str):
        node.pop("x-stability-level", None)
    sunset = node.get("x-sunset")
    if sunset is None:
        return
    if _sunset_passed(sunset):
        node.pop("x-sunset", None)
        node.pop("deprecated", None)


def _sunset_passed(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return True
    text = value.strip()
    try:
        if len(text) == 10:
            return date.fromisoformat(text) <= datetime.now(timezone.utc).date()
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed <= datetime.now(timezone.utc)
    except ValueError:
        return True
